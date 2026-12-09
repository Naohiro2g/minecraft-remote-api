"""b2 authentication: pairing flow, token storage, and auth reason sets.

protocol 21.0.0 b2 introduces token auth on the ``hello`` handshake. A token is
obtained out of band by *pairing*: ``auth.pairBegin`` returns a short human
``pair_code`` that the player types in Minecraft (``/mcremote pair <code>``),
and ``auth.pairPoll`` is polled until the server hands back the token
(wire-format §6.5, DECISIONS 2026-07-04-06).

The client contract (§6.5) is a single path: try ``hello`` first (with a stored
token if we have one) and only pair when the server answers ``auth_required``.
This unifies enforcement OFF (token-less hello succeeds, pairing auto-skipped)
and ON (invalid token -> token-less hello -> ``auth_required`` -> pair).
The orchestration lives in ``minecraft.create()``; this module provides the
pieces it composes: token persistence, the ``pair()`` poll loop, and the reason
classification that decides discard-vs-keep.
"""
import json
import locale
import os
import sys
import time

from .connection import McRemoteError, McRpcError, ConnectionLostError


class PairingExpiredError(McRemoteError):
    """The client clock expired pairing; no server code/reason is fabricated."""

    origin = "client"

    def __init__(self):
        super().__init__("Pairing was not approved or expired (client deadline)")


class PairingRequiredError(McRemoteError):
    """Authentication cannot continue because interactive pairing is off."""

    def __init__(self, reason=None):
        self.reason = reason
        suffix = f" (server reason: {reason})" if reason else ""
        super().__init__(
            "Pairing is required, but pair=False disables it"
            f"{suffix}. Retry with pair=True in an interactive session, "
            "or provide a credential before running non-interactively."
        )


# §6.3 authentication family: any of these means the token (if any) is no good
# -> discard it and re-pair. ``permission_denied`` is deliberately excluded: it
# is authorization (keep the token, the operation alone was refused). Version
# mismatch stays isolated as ``protocol_mismatch`` (§8), not an auth reason.
AUTH_DISCARD_REASONS = frozenset(
    {
        "token_expired",
        "token_revoked",
        "token_not_found",
        "token_invalid",
        "auth_required",
    }
)


def is_auth_discard(err):
    """True if ``err`` (an :class:`McRpcError`) is an auth-family failure whose
    remedy is to discard the current token and re-pair (§6.3)."""
    return isinstance(err, McRpcError) and err.reason in AUTH_DISCARD_REASONS


# --- token storage -------------------------------------------------------

def config_dir():
    """The mcremote config directory. ``MCREMOTE_CONFIG_DIR`` overrides;
    otherwise ``$XDG_CONFIG_HOME/mcremote`` then ``~/.config/mcremote``."""
    override = os.environ.get("MCREMOTE_CONFIG_DIR")
    if override:
        return override
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return os.path.join(base, "mcremote")


def _token_file():
    return os.path.join(config_dir(), "token.json")


def _read_all():
    """Load the whole token map; tolerate a missing or corrupt file."""
    try:
        with open(_token_file(), "r", encoding="utf8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_token(server_key):
    """Return the stored token for ``server_key``, or ``None``."""
    token = _read_all().get(server_key)
    return token if isinstance(token, str) and token else None


def save_token(server_key, token):
    """Persist ``token`` for ``server_key`` (file mode 0600, dir 0700).

    Written via a temp file + atomic replace so a crash can't truncate the
    store, and chmod'd before the token lands so it is never briefly world
    readable."""
    directory = config_dir()
    os.makedirs(directory, mode=0o700, exist_ok=True)
    data = _read_all()
    data[server_key] = token
    tmp = _token_file() + ".tmp"
    # Create the temp file with 0600 from the start (umask-independent).
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf8") as fh:
            json.dump(data, fh)
    except Exception:
        try:
            os.unlink(tmp)
        finally:
            raise
    os.replace(tmp, _token_file())


def clear_token(server_key):
    """Remove the stored token for ``server_key``; return True if removed."""
    data = _read_all()
    if server_key in data:
        del data[server_key]
        if data:
            tmp = _token_file() + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf8") as fh:
                json.dump(data, fh)
            os.replace(tmp, _token_file())
        else:
            try:
                os.unlink(_token_file())
            except OSError:
                pass
        return True
    return False


_DEFAULT = object()


def _env_first(*names):
    for name in names:
        if name in os.environ:
            return os.environ[name]
    return None


def resolve_token_key(
    address=_DEFAULT, port=_DEFAULT, *, sandbox=None, token_key=None
):
    """Resolve the local token store key without opening any connection."""
    if token_key or sandbox:
        return token_key or sandbox
    host = None if address is _DEFAULT else address
    port_arg = None if port is _DEFAULT else port
    if isinstance(host, str) and ":" in host and port_arg is None:
        raw_host, raw_port = host.rsplit(":", 1)
        if raw_host and raw_port.isascii() and raw_port.isdecimal():
            host = raw_host
            port_arg = int(raw_port)
    if host is None:
        env_host = _env_first("MCREMOTE_API_HOST", "JRP_API_HOST")
        host = env_host if env_host is not None else "localhost"
    if port_arg is None:
        env_port = _env_first("MCREMOTE_API_PORT", "JRP_API_PORT")
        resolved_port = 25575
        if env_port is not None:
            try:
                resolved_port = int(env_port)
            except ValueError:
                resolved_port = 25575
    else:
        resolved_port = int(port_arg)
    return f"{host}:{resolved_port}"


def forget_token(address=_DEFAULT, port=_DEFAULT, *, sandbox=None, token_key=None):
    """Delete only the local saved token for the target without connecting."""
    server_key = resolve_token_key(
        address, port, sandbox=sandbox, token_key=token_key
    )
    return server_key, clear_token(server_key)


# --- pairing -------------------------------------------------------------

def _dist_version():
    try:
        from importlib.metadata import version, PackageNotFoundError

        try:
            return version("minecraft-remote-api")
        except PackageNotFoundError:
            return "unknown"
    except Exception:
        return "unknown"


def _default_client():
    try:
        loc = locale.getlocale()[0] or "en"
    except Exception:
        loc = "en"
    return {"name": "mc_remote", "version": _dist_version(), "locale": loc}


def _display_pair_code(pair_code):
    pair_code = str(pair_code)
    if len(pair_code) == 6 and pair_code.isascii() and pair_code.isdigit():
        return f"{pair_code[:3]}-{pair_code[3:]}"
    return pair_code


def pair(
    conn,
    *,
    token_type="session",
    client=None,
    interval=1.5,
    stream=None,
    target=None,
    origin_hint=None,
):
    """Run the pairing flow and return a fresh token (§6.5).

    ``auth.pairBegin`` yields a 6-digit ``pair_code`` which is printed with
    instructions to ``stream`` (stdout by default); the player runs the shown
    ``/mcremote pair NNN-NNN`` command in chat. We then poll
    ``auth.pairPoll`` at
    ``interval`` seconds until ``result.status == "ok"`` (``"pending"`` is not
    an error). ``pair_expired`` / ``pair_not_found`` surface as
    :class:`McRpcError`; exceeding ``expires_in`` raises local
    :class:`PairingExpiredError` without fabricating a server code/reason.

    Only the token is returned -- ``player`` / ``permissions`` / ``dimension`` /
    ``origin`` come from the subsequent ``hello`` result, the single source
    (§6.2)."""
    if stream is None:
        stream = sys.stdout
    if target is None:
        addr = getattr(conn, "address", None)
        prt = getattr(conn, "port", None)
        if addr is not None and prt is not None:
            target = f"{addr}:{prt}"
    begin = conn.rpc(
        "auth.pairBegin",
        {"token_type": token_type, "client": client or _default_client()},
    )
    pairing_id = begin["pairing_id"]
    pair_code = begin["pair_code"]
    display_code = _display_pair_code(pair_code)
    expires_in = begin.get("expires_in")

    details = []
    if target:
        details.append(f"server: {target}")
    if origin_hint:
        details.append(f"origin: {origin_hint}")
    header_suffix = f" ({', '.join(details)})" if details else ""
    stream.write(
        f"\nPairing required{header_suffix}.\n"
        f"  Run in chat:  /mcremote pair {display_code}\n"
    )
    if expires_in:
        stream.write(f"  (code expires in {expires_in}s)\n")
    stream.write("Waiting for approval...\n")
    stream.flush()

    clock = getattr(conn, '_clock', time.monotonic)
    sleep = getattr(conn, '_pair_sleep', time.sleep)
    deadline = clock() + expires_in if expires_in else None
    def pause():
        until = clock() + interval
        if deadline is not None:
            until = min(until, deadline)
        waiter = getattr(conn, '_pair_wait_until', None)
        if waiter is not None:
            waiter(until)
        else:
            sleep(max(0, until - clock()))
    while True:
        if deadline is not None and clock() >= deadline:
            raise PairingExpiredError()
        try:
            if hasattr(conn, 'is_connected') and not conn.is_connected():
                conn.reconnect()
            poll = conn.rpc("auth.pairPoll", {"pairing_id": pairing_id})
        except (ConnectionLostError, OSError):
            if deadline is not None and clock() >= deadline:
                raise PairingExpiredError()
            # The lost poll ends here. The next poll continues the same pairing.
            pause()
            continue
        if poll.get("status") == "ok":
            return poll["token"]
        if deadline is not None and clock() >= deadline:
            raise PairingExpiredError()
        pause()
