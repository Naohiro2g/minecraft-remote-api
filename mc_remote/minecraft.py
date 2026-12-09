import copy
import os
import math
import time
import threading
import warnings
from collections.abc import Mapping
from enum import Enum
from typing import Literal, TypeVar, overload

from .connection import (
    Connection,
    McRemoteError,
    McRpcError,
    ConnectionLostError,
    RequestTimeoutError,
    RequestFailedError,
)
from .auth import (
    _DEFAULT as _AUTH_DEFAULT,
    PairingRequiredError,
    PairingExpiredError,
    pair as run_pairing,
    is_auth_discard,
    load_token,
    save_token,
    clear_token,
    forget_token,
)
from . import catalog as _catalog
from . import _constants_codegen
from . import projection as _projection
from . import wirescope as _wirescope
from .vec3 import Vec3
from .util import flatten
from .block_value import (
    BlockId,
    BlockValue,
    StateScalar,
    block_spec,
    decode_block_value,
)
from .dimension import (
    decode_build_context,
    require_dimension_key,
    require_dimension_ref,
)
from .direction_value import DirectionValue, decode_direction_value
from .entity_value import (
    EntityHandle,
    NearbyEntity,
    PoseValue,
    decode_entity_pose,
    decode_nearby_entities,
)
from .event_value import (
    BlockTarget,
    ChatPostedEvent,
    EntityTarget,
    EventBatch,
    EventContextMismatchError,
    EventValue,
    PickaxePokeEvent,
    PlayerTarget,
    ProjectileHitEvent,
    ProjectileTarget,
    decode_event_batch,
)
from .particle_value import BlockParticleData, DustData, ParticleSpec, particle_spec
from .resource_id import resource_id
from .sign_value import (
    LineValue,
    SignValue,
    decode_sign_value,
    line_spec,
    sign_face,
)
from .sound_value import SoundOptions, sound_options

_StateT = TypeVar("_StateT")
_TRACE_DELAY_UNSET = object()
_FORCE_UNSET = object()


class BuildMode(str, Enum):
    """Connection-scoped execution policy for block-setting commands."""

    DEBUG = "DEBUG"
    TRACE = "TRACE"
    FAST = "FAST"


DEFAULT_TRACE_DELAY: float = 0.25
MAX_TRACE_DELAY: float = 2.0


def _validate_build_mode(value):
    if not isinstance(value, BuildMode):
        raise TypeError("build_mode must be a BuildMode")
    return value


def _validate_trace_delay(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
        or value > MAX_TRACE_DELAY
    ):
        raise ValueError("trace_delay must be between 0 and 2.0 seconds")
    return float(value)

__all__ = [
    "Minecraft",
    "McRemoteError",
    "McRpcError",
    "ConnectionLostError",
    "RequestFailedError",
    "RequestTimeoutError",
    "PairingRequiredError",
    "PairingExpiredError",
    "CompletionUnknownError", "RequestNotSentError", "StaleEpochError",
    "ConnectionOptions", "LivenessOptions", "ReconnectOptions", "ReconnectInfo", "FlushInfo",
    "BuildMode",
    "DEFAULT_TRACE_DELAY",
    "MAX_TRACE_DELAY",
    "BlockValue",
    "BlockTarget",
    "ChatPostedEvent",
    "EntityHandle",
    "EntityTarget",
    "EventBatch",
    "EventContextMismatchError",
    "EventValue",
    "LineValue",
    "PickaxePokeEvent",
    "PlayerTarget",
    "ProjectileHitEvent",
    "ProjectileTarget",
    "SignValue",
    "DirectionValue",
    "NearbyEntity",
    "PoseValue",
    "ParticleSpec",
    "DustData",
    "BlockParticleData",
    "SoundOptions",
    "CatalogProjectionError",
    "CatalogProjectionWarning",
    "WireScopeWarning",
    "mcpy",
]


# Wire protocol version this client speaks (sent in the hello handshake and
# checked by the server). Distinct from the PyPI/distribution version.
PROTOCOL = "24.0.0"

CatalogProjectionError = _projection.CatalogProjectionError
CatalogProjectionWarning = _projection.CatalogProjectionWarning
WireScopeWarning = _wirescope.WireScopeWarning


def _integer_values(where, *values):
    parsed = []
    for index, value in enumerate(flatten(values)):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or int(value) != value
        ):
            raise ValueError(f"{where}[{index}] must be an integer")
        parsed.append(int(value))
    return parsed


def _finite_values(where, *values):
    parsed = []
    for index, value in enumerate(flatten(values)):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"{where}[{index}] must be a finite number")
        parsed.append(value)
    return parsed


def _add_exception_note(exception, note, *, cause=None):
    add_note = getattr(exception, "add_note", None)
    if add_note is not None:
        add_note(note)
        return
    if cause is not None and exception.__context__ is None:
        exception.__context__ = cause
        return
    warnings.warn(note, RuntimeWarning, stacklevel=3)


def _env_first(*names):
    for name in names:
        if name in os.environ:
            return os.environ[name]
    return None


from .reconnect import RecoveryMixin, StaleEpochError
from .connection import CompletionUnknownError, RequestNotSentError
from .connection_options import ConnectionOptions, LivenessOptions, ReconnectOptions, ReconnectInfo, FlushInfo, call_options


class Minecraft(RecoveryMixin):
    """Client for a running Minecraft server speaking protocol 23.x.

    protocol 24.0.0 surface: ``hello`` handshake (carrying an optional
    ``auth`` token, §6.1) plus ``setBlock`` / ``getBlock`` / ``setBlocks`` over
    structured block values, ``postToChat`` (wire ``chat.post``), paired-player
    position and pose helpers (``getPos`` / ``setPos`` / ``getPose`` /
    ``setPose``), the connection-scoped build
    state (``setDimension`` / ``setBuildOrigin``), and the live block/entity/
    particle catalog (``getCatalog`` / ``sync_constants``, wire ``catalog.get``,
    §7.2.1). Tokens are obtained by pairing (``auth.pairBegin`` /
    ``auth.pairPoll``, §6.5); :meth:`create` drives the unified connect flow
    (hello first, pair only on ``auth_required``, then sync the catalog if one
    is advertised). ``setBlock`` and ``setBlocks`` use connection-scoped
    DEBUG, TRACE, or FAST execution while retaining one public setter API;
    all other calls remain id-bearing requests. The legacy MCPI
    methods (entity / player / camera / events / sign / checkpoint / particle
    ...) were removed in the payload flip and will be re-introduced per
    protocol bump as they are ported to JSON-RPC."""

    def __init__(
        self,
        connection,
        *,
        build_mode=BuildMode.DEBUG,
        trace_delay=DEFAULT_TRACE_DELAY,
        _sleeper=None,
    ):
        self.conn = connection
        self._init_recovery()
        self.conn._result_callback = self._connection_result
        self._build_mode_lock = threading.RLock()
        self._context_lock = threading.RLock()
        self._build_mode = _validate_build_mode(build_mode)
        self._trace_delay = _validate_trace_delay(trace_delay)
        self._sleeper = _sleeper or time.sleep
        self._closed = False
        self._observer = None
        self._wirescope_runtime = None
        self._server_key = None
        self._catalog_connection_factory = None
        self._catalog_endpoint = (
            getattr(connection, "address", None),
            getattr(connection, "port", None),
            getattr(connection, "debug", False),
        )

        # Build state, scoped to this connection/stream (one instance = one
        # stream = one build state). Kept as a local record of what this stream
        # last set; the server is authoritative and applies the origin.
        self._dimension = "minecraft:overworld"
        self._origin = Vec3(200, 0, 200)

        # Populated by hello(); the server is the source of truth.
        self.protocol = None
        self.mc_version = None
        self.supported_mc_versions = []
        self.world_constants = {}
        self.dimension_constants = None
        self.y_sea = None
        self.catalog_hash = None
        self.session = None
        self.player = None
        self.permissions = None
        self._event_cursor = 0
        self._event_epoch = getattr(connection, "epoch", None)
        self._last_event_batch = None

    @property
    def connection_epoch(self):
        return getattr(self.conn, 'epoch', 0)

    @property
    def catalog_cache_matches(self):
        return self.catalog_hash is not None and self.catalog_hash == self._catalog_cache_hash

    def call_options(self, *, response_idle_timeout):
        return call_options(response_idle_timeout=response_idle_timeout)

    def hello(self, auth_token=None):
        """Handshake. Declares this client's protocol (and, if held, its auth
        token) and caches the server's hello response on this instance.

        The request sends the client protocol in an object param
        (``{"protocol": ...}``, the §6.1 canonical form); the server rejects a
        missing protocol (``protocol_required``) or a mismatch
        (``protocol_mismatch``). When ``auth_token`` is given it is sent as
        ``auth: {token}`` (§6.1); it is omitted otherwise, so a token-less
        hello stays ``{protocol}``-only and succeeds against a server running
        enforcement OFF. Under enforcement ON a missing/invalid token yields
        ``auth_required`` / ``token_invalid`` (§6.3) -- :meth:`create` catches
        these and pairs.

        The response carries ``protocol``, ``mc_version``,
        ``supported_mc_versions``, ``catalogHash`` (a scalar; ``null`` until a
        catalog lands -> a cache miss), ``world_constants`` (an object bundling
        informational world constants; currently just ``y_sea`` as
        ``number | null``, knowledge DECISIONS 2026-07-02-02, but a forward
        compatible bucket -- a future bN may add more dimension/generation
        facts such as ``y_ground``/``y_lava``/``y_cloud``/``steve_min_y``/
        ``steve_max_y`` without an envelope change; this client caches the
        whole object, not just ``y_sea``, so those show up in
        :meth:`sync_constants`'s generated ``world_info`` as soon as the
        server sends them), the current build state (``dimension`` /
        ``origin``),
        and the authenticated ``session`` / ``player`` / ``permissions``
        (§6.2, the single source for identity and permissions). World
        constants are informational only; the coordinate formula stays
        ``absolute_y = origin.y + dy``."""
        params = {"protocol": PROTOCOL}
        if self._hello_build is not None:
            params['build'] = self._hello_build
        if auth_token:
            params["auth"] = {"token": auth_token}
        resp = self._rpc("hello", params)
        if not isinstance(resp, dict):
            raise McRemoteError("hello result must be an object")
        server_protocol = resp.get("protocol")
        try:
            server_parts = tuple(int(part) for part in server_protocol.split("."))
            required_parts = tuple(int(part) for part in PROTOCOL.split("."))
            if len(server_parts) != 3 or any(part < 0 for part in server_parts):
                raise ValueError
        except (AttributeError, ValueError) as exc:
            raise McRemoteError("hello result.protocol must be major.minor.patch") from exc
        if server_parts[0] != required_parts[0] or server_parts[1] < required_parts[1]:
            # Incompatible hello must not be followed by flush or another request.
            try:
                abort = getattr(self.conn, "_close_epoch", None)
                if abort is not None:
                    abort(flush=False)
                else:
                    self.conn.close()
            except Exception:
                pass
            finally:
                self._closed = True
                self._close_wirescope_runtime()
            raise McRpcError(
                -32000,
                "Server protocol does not satisfy the client requirement",
                {"reason": "protocol_mismatch", "server": server_protocol,
                 "client_requires": PROTOCOL},
            )
        dimension = require_dimension_key(
            resp.get("dimension"), "hello result.dimension"
        )
        context = decode_build_context(
            {"dimension": dimension, "origin": resp.get("origin")},
            "hello build context",
        )
        self._last_hello = copy.deepcopy(resp)
        self.protocol = resp.get("protocol")
        self.mc_version = resp.get("mc_version")
        self.supported_mc_versions = resp.get("supported_mc_versions", [])
        # No top-level fallback -> an un-flipped server surfaces {} / None.
        self.world_constants = resp.get("world_constants") or {}
        raw_dim_constants = resp.get("dimension_constants")
        self.dimension_constants = (
            copy.deepcopy(raw_dim_constants)
            if isinstance(raw_dim_constants, Mapping)
            else None
        )
        self.y_sea = self.world_constants.get("y_sea")
        self.catalog_hash = resp.get("catalogHash")
        self.session = resp.get("session")
        self.server = resp.get("server")
        self.player = resp.get("player")
        self.permissions = resp.get("permissions")
        dimension, origin = context
        canonical_origin = Vec3(*origin)
        with self._context_lock:
            self._dimension = dimension
            self._origin = canonical_origin
        return resp

    @overload
    def setBlock(
        self, x, y, z, block_id: BlockId[_StateT], *, state: _StateT | None = None
    ) -> None: ...

    @overload
    def setBlock(
        self,
        x,
        y,
        z,
        block_id: str,
        *,
        state: Mapping[str, StateScalar] | None = None,
    ) -> None: ...

    def setBlock(self, x, y, z, block_id, *, state=None):
        """Set one block using a protocol 22 structured ``BlockSpec``.

        Vanilla ``block_id`` values may omit ``minecraft:``. ``state`` may be
        partial; ``None`` is normalized to an empty object. The server fills
        omitted properties from Minecraft defaults rather than merging with
        the block currently in the world.
        """
        coords = _integer_values("world.setBlock coordinates", x, y, z)
        self._execute_set(
            "world.setBlock", coords + [block_spec(block_id, state)]
        )
        return None

    def getBlock(self, x, y, z) -> BlockValue:
        """Return an immutable canonical :class:`BlockValue` snapshot."""
        coords = _integer_values("world.getBlock coordinates", x, y, z)
        return decode_block_value(self._rpc("world.getBlock", coords))

    def getBlocks(self, x0, y0, z0, x1, y1, z1) -> tuple[BlockValue, ...]:
        """Return canonical block snapshots in protocol-defined z-fastest order.

        The server normalizes each axis to inclusive min/max bounds and owns
        the per-axis and total work limits. The tuple and every BlockValue it
        contains are immutable observations.
        """

        coords = _integer_values(
            "world.getBlocks coordinates", x0, y0, z0, x1, y1, z1
        )
        result = self._rpc("world.getBlocks", coords)
        if not isinstance(result, list):
            raise McRemoteError("world.getBlocks result must be an array")
        return tuple(decode_block_value(value) for value in result)

    @overload
    def getHeight(self, x, z) -> int: ...

    @overload
    def getHeight(self, x, z, max_y) -> int: ...

    def getHeight(self, x, z, max_y=None):
        """Return the highest exposed block at ``x,z`` up to inclusive max_y."""

        params = _integer_values("world.getHeight coordinates", x, z)
        if max_y is not None:
            params.extend(_integer_values("world.getHeight max_y", max_y))
        result = self._rpc("world.getHeight", params)
        if isinstance(result, bool) or not isinstance(result, int):
            raise McRemoteError("world.getHeight result must be an integer")
        return result

    def getDirection(self) -> DirectionValue:
        """Return the paired player's canonical current direction.

        The server owns normalization and six-decimal ``HALF_UP`` output.
        This wrapper only validates the returned wire array and projects it to
        an immutable tuple.
        """

        return decode_direction_value(
            self._rpc("player.getDirection", []),
            "player.getDirection result",
        )

    def setDirection(self, x, y, z) -> DirectionValue:
        """Set only the paired player's rotation from a finite direction.

        Input precision and magnitude are sent unchanged. The plugin performs
        scale-safe normalization and returns a canonical post-read direction.
        """

        params = _finite_values("player.setDirection", x, y, z)
        return decode_direction_value(
            self._rpc("player.setDirection", params),
            "player.setDirection result",
        )

    def getEntityDirection(self, handle: str) -> DirectionValue:
        """Return the direction of an epoch-scoped opaque entity handle."""

        if not isinstance(handle, str):
            raise TypeError("entity handle must be a string")
        return decode_direction_value(
            self._rpc("entity.getDirection", [handle]),
            "entity.getDirection result",
        )

    def setEntityDirection(self, handle: str, x, y, z) -> DirectionValue:
        """Set only an opaque handle target's rotation and return post-read."""

        if not isinstance(handle, str):
            raise TypeError("entity handle must be a string")
        params = [handle, *_finite_values("entity.setDirection", x, y, z)]
        return decode_direction_value(
            self._rpc("entity.setDirection", params),
            "entity.setDirection result",
        )

    def strikeLightning(self, x, y, z) -> None:
        """Request one damage-capable full lightning strike.

        Coordinates are finite values relative to the current stream origin.
        The operation is non-idempotent and is never retried by this wrapper.
        """

        params = _finite_values("world.strikeLightning", x, y, z)
        result = self._rpc("world.strikeLightning", params)
        if result is not None:
            raise McRemoteError("world.strikeLightning success result must be null")
        return None

    def getSign(self, x, y, z) -> SignValue:
        """Read a sign's canonical front/back text and waxed state.

        Works even on a waxed sign (read is never blocked by waxing)."""
        coords = _integer_values("world.getSign coordinates", x, y, z)
        return decode_sign_value(self._rpc("world.getSign", coords))

    def setSign(self, x, y, z, *, front=None, back=None) -> None:
        """Replace the given sign face(s) with a strict 4-line value.

        Each specified face is a 4-element sequence of ``LineSpec`` (a bare
        string, or a ``{text, color?, decorations?}`` mapping) and fully
        replaces that face's 4 lines; an omitted face is left untouched. At
        least one of ``front``/``back`` is required. Raises on a waxed sign
        (``sign_waxed``) and never leaves a partial write."""
        coords = _integer_values("world.setSign coordinates", x, y, z)
        params = coords + [sign_face(front=front, back=back)]
        result = self._rpc("world.setSign", params)
        if result is not None:
            raise McRemoteError("world.setSign success result must be null")
        return None

    def updateSignLine(self, x, y, z, face, line_index, line) -> None:
        """Patch exactly one sign line, leaving the other 3 lines and the
        other face untouched. ``face`` is ``"front"`` or ``"back"``;
        ``line_index`` is 0-based (``0..3``); ``line`` is one ``LineSpec``.
        Raises on a waxed sign (``sign_waxed``) and never leaves a partial
        write."""
        if face not in ("front", "back"):
            raise ValueError("face must be 'front' or 'back'")
        if (
            isinstance(line_index, bool)
            or not isinstance(line_index, int)
            or not 0 <= line_index <= 3
        ):
            raise ValueError("line_index must be an integer between 0 and 3")
        coords = _integer_values("world.updateSignLine coordinates", x, y, z)
        params = coords + [face, line_index, line_spec(line)]
        result = self._rpc("world.updateSignLine", params)
        if result is not None:
            raise McRemoteError("world.updateSignLine success result must be null")
        return None

    @overload
    def spawnParticle(
        self,
        x,
        y,
        z,
        offset_x,
        offset_y,
        offset_z,
        particle: str | ParticleSpec,
        speed,
        count,
    ) -> int: ...

    @overload
    def spawnParticle(
        self,
        x,
        y,
        z,
        offset_x,
        offset_y,
        offset_z,
        particle: str | ParticleSpec,
        speed,
        count,
        force: bool,
    ) -> int: ...

    def spawnParticle(
        self,
        x,
        y,
        z,
        offset_x,
        offset_y,
        offset_z,
        particle: str | ParticleSpec,
        speed,
        count,
        force=_FORCE_UNSET,
    ):
        """Spawn a particle from a namespace ID or a ParticleSpec mapping.

        ParticleSpec accepts receiver ``world`` (default) or ``self`` and dust
        color/size or block data. Validation errors retain the server's reason;
        explicit data=None is sent as JSON null and rejected by the server.
        This remains an id-bearing request in every build mode.
        """

        position = _finite_values("world.spawnParticle position", x, y, z)
        offsets = _finite_values(
            "world.spawnParticle offsets", offset_x, offset_y, offset_z
        )
        speed_value = _finite_values("world.spawnParticle speed", speed)[0]
        if any(value < 0 for value in offsets) or speed_value < 0:
            raise ValueError("particle offsets and speed must be non-negative")
        count_value = _integer_values("world.spawnParticle count", count)[0]
        if count_value < 0:
            raise ValueError("particle count must be non-negative")
        params = position + offsets + [
            particle_spec(particle),
            speed_value,
            count_value,
        ]
        if force is not _FORCE_UNSET:
            if not isinstance(force, bool):
                raise TypeError("force must be a boolean")
            params.append(force)
        result = self._rpc("world.spawnParticle", params)
        if isinstance(result, bool) or not isinstance(result, int) or result < 0:
            raise McRemoteError(
                "world.spawnParticle result must be a non-negative integer"
            )
        return result

    def spawnEntity(self, x, y, z, entity) -> EntityHandle:
        """Spawn an entity and return its opaque connection-epoch handle."""

        params = _finite_values("world.spawnEntity position", x, y, z)
        params.append(resource_id(entity, "entity"))
        result = self._rpc("world.spawnEntity", params)
        try:
            return self._bind_handle(EntityHandle(result))
        except ValueError as exc:
            raise McRemoteError(f"invalid world.spawnEntity result: {exc}") from exc

    def playSound(
        self, x, y, z, sound_id: str, *,
        volume: int | float | None = None,
        pitch: int | float | None = None,
        note: int | None = None,
        receiver: Literal["world", "self"] | None = "world",
    ) -> None:
        """Play a registry sound at an origin-relative continuous position.

        Options: volume 0..1, pitch 0.5..2 OR note 0..24, receiver world/self.
        None omits a control. With neither pitch nor note, the server uses
        pitch 1.0. Specifying both raises ValueError before sending a request.
        Server errors propagate unchanged.
        """
        params = _finite_values("world.playSound position", x, y, z)
        params.append(resource_id(sound_id, "sound_id"))
        options = sound_options(volume=volume, pitch=pitch, note=note, receiver=receiver)
        if options:
            params.append(options)
        if self._rpc("world.playSound", params) is not None:
            raise McRemoteError("world.playSound result must be null")

    def playBlockSound(
        self, x, y, z, kind: str, *,
        volume: int | float | None = None,
        pitch: int | float | None = None,
        note: int | None = None,
        receiver: Literal["world", "self"] | None = "world",
    ) -> None:
        """Play place/hit/break/step/fall for a block at integer coordinates.

        Omitted fields use that block's raw SoundGroup volume/pitch. Explicit
        pitch or note replaces the group pitch. None omits a control; both
        pitch and note raise ValueError before RPC. An air block yields no_block.
        """
        params = _integer_values("world.playBlockSound position", x, y, z)
        if not isinstance(kind, str):
            raise TypeError("block sound kind must be a string")
        params.append(kind)
        options = sound_options(volume=volume, pitch=pitch, note=note, receiver=receiver)
        if options:
            params.append(options)
        if self._rpc("world.playBlockSound", params) is not None:
            raise McRemoteError("world.playBlockSound result must be null")

    def getNearbyEntities(self, x, y, z, radius, max_entities) -> tuple[NearbyEntity, ...]:
        """Query non-player entities without loading chunks, in distance order.

        The center and returned positions are relative to this stream's origin.
        Radius is 0..64 and max_entities is 1..64; lower server policy caps may
        reject a request. Handles belong to this connection epoch. The result
        is a snapshot: an entity can disappear before the next operation.
        """

        params = _finite_values("world.getNearbyEntities", x, y, z, radius)
        limit = _integer_values("world.getNearbyEntities max_entities", max_entities)[0]
        if not 0 <= radius <= 64 or not 1 <= limit <= 64:
            raise ValueError("radius must be 0..64 and max_entities must be 1..64")
        entries = decode_nearby_entities(
            self._rpc("world.getNearbyEntities", params + [limit]), limit
        )
        for entry in entries:
            self._bind_handle(entry.handle)
        return entries

    def getEntityPose(self, handle: str) -> PoseValue:
        """Read an entity's dimension and origin-relative pose."""

        if not isinstance(handle, str):
            raise TypeError("entity handle must be a string")
        return decode_entity_pose(self._rpc("entity.getPose", [handle]))

    def setEntityPose(self, handle: str, dimension, x, y, z, yaw, pitch) -> PoseValue:
        """Teleport once and return the server's post-read pose.

        A successful dimension move retains the handle. Neither the stream's
        build dimension nor its origin changes. Entity AI may move it later.
        """

        if not isinstance(handle, str):
            raise TypeError("entity handle must be a string")
        dimension = require_dimension_ref(dimension, "dimension")
        values = _finite_values("entity.setPose", x, y, z, yaw, pitch)
        if not -90 <= pitch <= 90:
            raise ValueError("entity.setPose pitch must be -90..90")
        return decode_entity_pose(
            self._rpc("entity.setPose", [handle, dimension] + values)
        )

    def removeEntity(self, handle: str) -> None:
        """Remove an entity; the server immediately invalidates its handle."""

        if not isinstance(handle, str):
            raise TypeError("entity handle must be a string")
        if self._rpc("entity.remove", [handle]) is not None:
            raise McRemoteError("entity.remove success result must be null")

    def pollEvents(self, max_events=None) -> EventBatch:
        """Poll this connection epoch without destructively dequeuing events.

        The cursor advances only after a complete, valid response. A lost
        response therefore retries from the same ``after_sequence``. Omitting
        ``max_events`` delegates the batch size to the server. An explicit
        value is a positive client-requested upper bound.

        Unknown event types are omitted after validating their common fields.
        The server's cursor and loss counters include these omitted events.
        """

        with self._event_lock:
            self._ensure_ready()
            epoch = getattr(self.conn, "epoch", None)
            if epoch != self._event_epoch:
                self._event_cursor = 0
                self._event_epoch = epoch
                self._last_event_batch = None
            after_sequence = self._event_cursor
            params = [after_sequence]
            if max_events is not None:
                max_events_value = _integer_values(
                    "events.poll max_events", max_events
                )[0]
                if max_events_value < 1:
                    raise ValueError("events.poll max_events must be positive")
                params.append({"max_events": max_events_value})
            result = self._rpc("events.poll", params)
            after_sequence = getattr(self._call_local, 'after_sequence', after_sequence)
            batch = decode_event_batch(result, after_sequence=after_sequence)
            previous = self._last_event_batch
            if previous is not None:
                if batch.latest_sequence < previous.latest_sequence:
                    raise McRemoteError("events.poll latest_sequence moved backwards")
                if any(
                    batch.loss_totals[key] < previous.loss_totals[key]
                    for key in previous.loss_totals
                ):
                    raise McRemoteError("events.poll loss counter moved backwards")
            for event in batch.events:
                target = getattr(event, "target", None)
                if hasattr(target, "handle"):
                    self._bind_handle(target.handle)
            if getattr(self._call_local, "epoch", self.connection_epoch) == self.connection_epoch:
                self._event_cursor = batch.through_sequence
                self._last_event_batch = batch
            return batch

    def assertEventContext(self, event: EventValue) -> None:
        """Reject use of event coordinates under a changed build context.

        Events retain the dimension and origin captured when they occurred.
        This local guard never discards an event or changes build state;
        callers use it immediately before passing an event-relative position
        to a ``world.*`` operation.
        """

        if not isinstance(
            event,
            (PickaxePokeEvent, ChatPostedEvent, ProjectileHitEvent),
        ):
            raise TypeError("event must be a protocol 23 event value")
        with self._context_lock:
            current_dimension = self._dimension
            current_origin = (
                self._origin.x,
                self._origin.y,
                self._origin.z,
            )
        if event.dimension != current_dimension or event.origin != current_origin:
            raise EventContextMismatchError(
                event_dimension=event.dimension,
                event_origin=event.origin,
                current_dimension=current_dimension,
                current_origin=current_origin,
            )
        return None

    @overload
    def setBlocks(
        self,
        x0,
        y0,
        z0,
        x1,
        y1,
        z1,
        block_id: BlockId[_StateT],
        *,
        state: _StateT | None = None,
    ) -> None: ...

    @overload
    def setBlocks(
        self,
        x0,
        y0,
        z0,
        x1,
        y1,
        z1,
        block_id: str,
        *,
        state: Mapping[str, StateScalar] | None = None,
    ) -> None: ...

    def setBlocks(self, x0, y0, z0, x1, y1, z1, block_id, *, state=None):
        """Fill a cuboid using one protocol 22 structured ``BlockSpec``."""
        coords = _integer_values(
            "world.setBlocks coordinates", x0, y0, z0, x1, y1, z1
        )
        self._execute_set(
            "world.setBlocks", coords + [block_spec(block_id, state)]
        )
        return None

    @property
    def build_mode(self) -> BuildMode:
        """The current read-only connection execution mode."""

        with self._build_mode_lock:
            return self._build_mode

    @property
    def trace_delay(self) -> float:
        """The read-only TRACE delay in seconds for future setters."""

        with self._build_mode_lock:
            return self._trace_delay

    def _execute_set(self, method, params):
        self._ensure_ready()
        self._deliver_reconnect()
        pending = None
        result = None
        with self._build_mode_lock:
            mode = self._build_mode
            delay = self._trace_delay
            if mode is BuildMode.FAST:
                notify = getattr(self.conn, "notify", None)
                if notify is None:
                    raise McRemoteError(
                        "FAST mode requires notification-capable connection"
                    )
                notify(method, params)
            else:
                enqueue = getattr(self.conn, "_enqueue_request", None)
                if enqueue is None:
                    # Synchronous test doubles use the call itself as their
                    # registration point for transition ordering.
                    result = self._rpc(method, params)
                else:
                    pending = enqueue(method, params)

        if mode is BuildMode.FAST:
            return None
        if pending is not None:
            result = pending.result()
        if result is not None:
            raise McRemoteError(f"{method} success result must be null")
        if mode is BuildMode.TRACE:
            self._sleeper(delay)
        return None

    @overload
    def setBuildMode(self, mode: BuildMode) -> None: ...

    @overload
    def setBuildMode(self, mode: BuildMode, *, trace_delay: float) -> None: ...

    def setBuildMode(self, mode, *, trace_delay=_TRACE_DELAY_UNSET):
        """Flush earlier commands, then atomically install a new build mode.

        TRACE delays from 0 through 2.0 seconds are accepted without clamping.
        A flush timeout keeps the previous mode and closes the connection
        because completion of preceding commands is unknown.
        """

        mode = _validate_build_mode(mode)
        with self._build_mode_lock:
            delay = (
                self._trace_delay
                if trace_delay is _TRACE_DELAY_UNSET
                else _validate_trace_delay(trace_delay)
            )
            if mode is self._build_mode and delay == self._trace_delay:
                return None
            self.flush()
            self._build_mode = mode
            self._trace_delay = delay
        return None

    def flush(self) -> None:
        """Wait for preceding commands without reading world state.

        A timeout means completion is unknown. The request is not retried and
        the connection is reclaimed before :class:`RequestTimeoutError` is
        raised.
        """

        self._ensure_ready()
        self._deliver_reconnect()
        flush = getattr(self.conn, "flush", None)
        if flush is None:
            raise McRemoteError("connection does not support connection.flush")
        try:
            result = flush()
        except RequestTimeoutError as exc:
            try:
                self.conn.close()
            except Exception as cleanup_exc:
                _add_exception_note(
                    exc,
                    "connection cleanup after timeout also failed: "
                    f"{type(cleanup_exc).__name__}: {cleanup_exc}",
                    cause=cleanup_exc,
                )
            finally:
                self._close_wirescope_runtime()
            raise
        if result is not None:
            raise McRemoteError("connection.flush success result must be null")
        self._record_flush()
        return None

    def setDimension(self, dimension):
        """Set this stream's build dimension from a protocol 22 DimensionRef."""

        dimension = require_dimension_ref(dimension, "dimension")
        return self._rpc("build.setDimension", [dimension])

    def setBuildOrigin(self, x, y, z):
        """Set the build origin (x, y, z). Default is (200, 0, 200).
        Coordinates are absolute; no implicit Y offset is applied (abs y =
        origin y + dy)."""
        coords = _integer_values("build.setOrigin coordinates", x, y, z)
        return self._rpc("build.setOrigin", coords)

    def postToChat(self, message) -> None:
        """Post a chat message; successful ``chat.post`` returns null."""
        result = self._rpc("chat.post", [message])
        if result is not None:
            raise McRemoteError("chat.post success result must be null")

    def getPos(self):
        """Get the paired player's current dimension and position.

        Returns ``{"dimension": ..., "pos": [x, y, z]}``, with ``pos``
        expressed relative to this stream's build origin. The target player
        is the authenticated/pair-bound player; the client never sends a
        player name.
        """
        return self._rpc("player.getPos", [])

    def setPos(self, dimension, x, y, z):
        """Move the paired player to a dimension and origin-relative position.

        ``dimension`` is explicit and does not depend on this stream's build
        dimension.
        The server applies ``absolute = stream.origin + [x, y, z]`` and returns
        the same shape as :meth:`getPos`.
        """
        dimension = require_dimension_ref(dimension, "dimension")
        coords = _finite_values("player.setPos coordinates", x, y, z)
        return self._rpc("player.setPos", [dimension] + coords)

    def getPose(self):
        """Get the paired player's current position and orientation.

        Returns ``{"dimension": ..., "pos": [x, y, z], "yaw": ...,
        "pitch": ...}``. Position is relative to this stream's build origin.
        The target is the authenticated/pair-bound player; no player identity
        is sent.
        """
        return self._rpc("player.getPose", [])

    def setPose(self, dimension, x, y, z, yaw, pitch):
        """Move and orient the paired player with one atomic server operation.

        ``dimension`` is explicit, position is relative to this stream's build
        origin, and all five numeric values retain their fractional precision.
        The server validates finite values and the pitch range, normalizes yaw,
        and returns the resulting pose in the same shape as :meth:`getPose`.
        """
        dimension = require_dimension_ref(dimension, "dimension")
        return self._rpc("player.setPose", [dimension, x, y, z, yaw, pitch])

    def _get_catalog_on_current_stream(self):
        """Fetch on this instance's stream (auxiliary instances only)."""
        return self._rpc("catalog.get", [])

    def _catalog_stream(self):
        factory = self._catalog_connection_factory
        address, port, debug = self._catalog_endpoint
        if (
            factory is None
            or address is None
            or port is None
            or self._server_key is None
        ):
            raise _projection.CatalogProjectionError(
                "fetch",
                "catalog sync needs connection endpoint metadata; "
                "use Minecraft.create()",
            )
        auxiliary = None
        try:
            auxiliary = Minecraft(factory(address, port, debug))
            auxiliary._server_key = self._server_key
            auxiliary._catalog_endpoint = self._catalog_endpoint
            auxiliary._catalog_connection_factory = factory
            auxiliary.authenticate(self._server_key, pair=False)
        except Exception as exc:
            if auxiliary is not None:
                try:
                    auxiliary.close()
                except Exception:
                    pass
            if isinstance(exc, _projection.CatalogProjectionError):
                raise
            raise _projection.CatalogProjectionError(
                "fetch", "could not open the short-lived catalog stream", cause=exc
            ) from exc
        return auxiliary

    def _fetch_catalog_separately(self):
        auxiliary = self._catalog_stream()
        try:
            if auxiliary.catalog_hash != self.catalog_hash:
                raise _catalog.CatalogError(
                    "catalogHash changed between the build-stream hello and "
                    "the catalog-stream hello; retry the sync"
                )
            return auxiliary._get_catalog_on_current_stream()
        except _catalog.CatalogError as exc:
            raise _projection.CatalogProjectionError(
                "validate", "catalog stream did not match the build hello", cause=exc
            ) from exc
        except Exception as exc:
            raise _projection.CatalogProjectionError(
                "fetch", "catalog.get failed on the short-lived stream", cause=exc
            ) from exc
        finally:
            try:
                auxiliary.close()
            except Exception:
                pass

    def getCatalog(self):
        """Fetch the live block/entity/particle catalog from the server
        (wire method ``catalog.get``, §7.2.1). Authenticated only
        (``auth_required`` otherwise); v1 has no paging or version
        switching -- the whole current registry comes back in one response
        as ``{catalogHash, block, entity, particle}``. The fetch always uses
        a separate short-lived authenticated stream, so it cannot reset or
        close this instance's connection-scoped build state. Most callers
        want :meth:`sync_constants` instead, which adds caching, integrity
        verification, and publishes the generated projection."""
        self._ensure_ready()
        self._deliver_reconnect()
        return self._fetch_catalog_separately()

    def sync_constants(self, target_dir=None, force=False):
        """Ensure the connected server's catalog is cached locally and
        publish the CWD ``mc_constants.py`` plus manifest projection from it
        (mc-constants-design_ja.md; DECISIONS 2026-08-02-05/06).

        No-ops (returns ``None``) if ``hello`` did not advertise a
        ``catalogHash`` -- the server has no catalog to offer yet, or this
        session is unauthenticated. Otherwise: reuse the local cache for
        this ``catalogHash`` if present, else fetch on a separate short-lived
        stream and validate + cache the result. Folds this
        session's whole ``world_constants`` (from ``hello``, currently just
        ``y_sea`` but forward compatible with a future bN sending more) into
        the generated file's ``world_info`` class alongside ``block`` /
        ``entity`` / ``particle``. ``force=True`` re-fetches even if a cache
        entry already exists for this ``catalogHash``. Returns the written
        file's path, or ``None`` if there was no catalog to sync. This explicit
        method is strict and raises :class:`CatalogProjectionError` with a
        stable ``stage``; it never closes the build stream. :meth:`create`
        calls it automatically unless ``sync_catalog=False``, but turns such
        failures into :class:`CatalogProjectionWarning` and still returns the
        connected client."""
        self._ensure_ready()
        self._deliver_reconnect()
        if not self.catalog_hash:
            return None

        try:
            target_dir = os.path.abspath(
                target_dir or _projection.default_projection_dir()
            )
            # Policy is checked before cache/network work.  In a Git project a
            # missing ignore rule means no projection files are created at all.
            _projection.ensure_projection_allowed(target_dir)
        except _projection.CatalogProjectionError:
            raise
        except Exception as exc:
            raise _projection.CatalogProjectionError(
                "ignore", "could not verify project ignore policy", cause=exc
            ) from exc

        try:
            data = None if force else _catalog.load_cached_catalog(self.catalog_hash)
        except Exception as exc:
            raise _projection.CatalogProjectionError(
                "cache", "could not inspect the raw catalog cache", cause=exc
            ) from exc
        if data is None:
            data = self._fetch_catalog_separately()
            try:
                _catalog.validate_catalog(data, expected_hash=self.catalog_hash)
            except Exception as exc:
                raise _projection.CatalogProjectionError(
                    "validate", "catalog validation failed", cause=exc
                ) from exc
            try:
                _catalog.save_cached_catalog(self.catalog_hash, data)
            except Exception as exc:
                raise _projection.CatalogProjectionError(
                    "cache", "could not save the validated raw catalog", cause=exc
                ) from exc
        self._catalog_cache_hash = self.catalog_hash
        try:
            raw_world = self.world_constants or {}
            y_sea = _constants_codegen._coerce_dimension_number(raw_world.get("y_sea"))
            world_info = {
                key.upper(): value
                for key, value in raw_world.items()
                if value is not None
            }
            world_info["Y_SEA"] = y_sea

            if isinstance(self.dimension_constants, Mapping) and any(
                isinstance(k, str) and k for k in self.dimension_constants
            ):
                dim_constants = {
                    dim_key: {
                        ck: _constants_codegen._coerce_dimension_number(
                            dim_val.get(ck) if isinstance(dim_val, Mapping) else None
                        )
                        for ck in _constants_codegen.DIMENSION_CONSTANT_KEYS
                    }
                    for dim_key, dim_val in sorted(self.dimension_constants.items())
                    if isinstance(dim_key, str) and dim_key
                }
            elif isinstance(self._dimension, str) and self._dimension:
                dim_constants = {
                    self._dimension: {
                        ck: (y_sea if ck == "y_sea" else None)
                        for ck in _constants_codegen.DIMENSION_CONSTANT_KEYS
                    }
                }
            else:
                dim_constants = {}

            source, stub = _constants_codegen.generate_projection(
                data,
                self.mc_version,
                self.catalog_hash,
                world_info=world_info,
                dimension_constants=dim_constants,
            )
        except Exception as exc:
            raise _projection.CatalogProjectionError(
                "generate", "could not generate mc_constants projection", cause=exc
            ) from exc
        world_fingerprint = {
            "y_sea": y_sea,
            "dimension_constants": dim_constants,
        }
        try:
            return _projection.publish_projection(
                source,
                stub,
                self.catalog_hash,
                target_dir=target_dir,
                world_fingerprint=world_fingerprint,
            )
        except _projection.CatalogProjectionError:
            raise
        except Exception as exc:
            raise _projection.CatalogProjectionError(
                "publish", "catalog projection publication failed", cause=exc
            ) from exc

    def close(self):
        """Flush pending FAST commands and close the Minecraft connection."""
        self._recovery_cancel.set()
        if self._closed:
            return True
        try:
            self.conn.close()
        finally:
            self._closed = True
            self._close_wirescope_runtime()
        return True

    def _close_wirescope_runtime(self):
        runtime = self._wirescope_runtime
        if runtime is None:
            return
        self._wirescope_runtime = None
        try:
            if (
                getattr(runtime, "_mc_ref", None) is not None
                and hasattr(runtime, "on_client_close")
            ):
                runtime.on_client_close()
            else:
                runtime.close()
        except Exception:
            warnings.warn(
                "WireScope cleanup failed; Minecraft is already closed",
                _wirescope.WireScopeWarning,
                stacklevel=2,
            )

    def __enter__(self) -> "Minecraft":
        if self._closed:
            raise McRemoteError("Minecraft connection is already closed")
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.close()
        else:
            try:
                self.close()
            except Exception as close_exc:
                # Preserve the learner's original exception while still making
                # the completion-guarantee failure visible.
                _add_exception_note(
                    exc,
                    "Minecraft close/flush also failed while preserving the "
                    "active exception: "
                    f"{type(close_exc).__name__}: {close_exc}",
                    cause=close_exc,
                )
        return False

    def _hello_attempt(self, server_key, token):
        """One auth attempt, preserving the server error and token disposition."""
        try:
            return self.hello(token)
        except McRpcError as exc:
            if is_auth_discard(exc):
                clear_token(server_key)
            raise

    def _pairing_origin_hint(self):
        if self._hello_build is not None:
            ox, oy, oz = self._hello_build["origin"]
            return f"({ox}, {oy}, {oz})"
        return "(200, 0, 200) [default]"

    def authenticate(self, server_key, token_type="session", pair=True, target=None):
        """Try a saved token, then token-less hello before pairing if required.

        Pairing is attempted at most once. Errors after that attempt propagate;
        invalid tokens are discarded, but authorization/version errors keep them.
        """
        token = load_token(server_key)
        paired = False
        while True:
            try:
                return self._hello_attempt(server_key, token)
            except McRpcError as exc:
                if not is_auth_discard(exc) or paired:
                    raise
                if exc.reason != "auth_required":
                    if token is None:
                        raise
                    token = None
                    self.conn.reconnect()
                    continue
                if not pair:
                    raise PairingRequiredError(exc.reason) from exc
                paired = True
                self.conn.reconnect()
                token = run_pairing(
                    self.conn,
                    token_type=token_type,
                    target=target,
                    origin_hint=self._pairing_origin_hint(),
                )
                save_token(server_key, token)
                self.conn.reconnect()

    @staticmethod
    def forget(
        address: str | None = None,
        port: int | None = None,
        *,
        sandbox: str | None = None,
        token_key: str | None = None,
    ) -> bool:
        """Delete only the local saved token for a server without connecting.

        Does not revoke tokens on the server. The next :meth:`create` call
        for that target will pair again when required. Returns ``True`` if a
        saved token existed and was removed, ``False`` otherwise."""
        _server_key, removed = forget_token(
            _AUTH_DEFAULT if address is None else address,
            _AUTH_DEFAULT if port is None else port,
            sandbox=sandbox,
            token_key=token_key,
        )
        return removed

    @staticmethod
    def create(
        address="localhost",
        port=25575,
        debug=False,
        handshake=True,
        sandbox=None,
        token_type="session",
        pair=True,
        token_key=None,
        sync_catalog=True,
        wirescope=None,
        connection_options=None,
        on_reconnect=None,
        build=None,
        build_mode=BuildMode.DEBUG,
        trace_delay=DEFAULT_TRACE_DELAY,
    ) -> "Minecraft":
        """Connect and run the unified b2 auth flow (§6.5).

        Tries ``hello`` first, reusing a stored token if one exists for this
        server. Under enforcement OFF a token-less hello just succeeds and
        pairing never runs. Under ON (or when the stored token is stale) the
        server answers with an auth-family reason; we discard the bad token,
        pair once (printing the pair code to stdout and blocking until the
        player approves), persist the fresh token, and retry hello. Non-auth
        errors (``permission_denied``, ``protocol_mismatch``) propagate. Set
        ``pair=False`` to disable the interactive pairing fallback.

        ``token_key`` controls the local token-store entry. By default it is
        ``"{address}:{port}"``. ``sandbox`` is kept as a compatibility alias for
        this local key only; it is never sent in ``hello.params`` (§6.1).

        ``sync_catalog`` (default ``True``) additionally calls
        :meth:`sync_constants` after a successful handshake. Cache misses use
        a separate short-lived stream and publish ``mc_constants.py`` plus its
        manifest. Projection failures are non-fatal actionable warnings; pass
        ``False`` to skip catalog cache/projection work entirely.

        ``wirescope`` accepts ``None``/``False`` (fully disabled), ``True``
        (the permanent low-floor alias for ``WireScopeStation.local()``), or
        an explicit ``WireScopeStation.local()`` descriptor.  WireScope
        preflight and observer failures warn but never block Minecraft.

        ``build_mode`` defaults to :attr:`BuildMode.DEBUG`. ``trace_delay`` is
        the connection-local TRACE pause in seconds, accepts the inclusive
        range ``0`` through ``2.0``, and defaults to ``0.25``. Neither value
        is sent in hello or method params."""
        build_mode = _validate_build_mode(build_mode)
        trace_delay = _validate_trace_delay(trace_delay)
        env_host = _env_first("MCREMOTE_API_HOST", "JRP_API_HOST")
        if env_host is not None:
            address = env_host
        env_port = _env_first("MCREMOTE_API_PORT", "JRP_API_PORT")
        if env_port is not None:
            try:
                port = int(env_port)
            except ValueError:
                pass
        station = _wirescope._coerce_station(wirescope)
        runtime = None
        if station is not None:
            try:
                runtime = _wirescope._start_station(station)
            except _wirescope._WireScopeStartError as exc:
                warnings.warn(
                    f"WireScope was not started: {exc}; Minecraft will continue",
                    _wirescope.WireScopeWarning,
                    stacklevel=2,
                )
            except Exception:
                warnings.warn(
                    "WireScope station preflight failed; Minecraft will continue",
                    _wirescope.WireScopeWarning,
                    stacklevel=2,
                )
        connection_factory = Connection
        mc = None
        try:
            mc = Minecraft(
                (connection_factory(address, port, debug) if connection_options is None
                 else connection_factory(address, port, debug, connection_options=connection_options)),
                build_mode=build_mode,
                trace_delay=trace_delay,
            )
            mc._on_reconnect = on_reconnect
            if on_reconnect is not None and not callable(on_reconnect):
                raise TypeError('on_reconnect must be callable')
            if build is not None:
                dimension, origin = decode_build_context(build, 'hello build')
                mc._hello_build = {'dimension':dimension, 'origin':list(origin)}
            mc._wirescope_runtime = runtime
            if runtime is not None:
                attach_observer = getattr(mc.conn, "set_observer", None)
                try:
                    mc._observer = runtime.observer()
                    if attach_observer is None:
                        raise RuntimeError("connection has no observer hook")
                    attach_observer(mc._observer)
                except Exception:
                    if attach_observer is not None:
                        try:
                            attach_observer(None)
                        except Exception:
                            pass
                    try:
                        runtime.close()
                    except Exception:
                        pass
                    runtime = None
                    mc._wirescope_runtime = None
                    mc._observer = None
                    warnings.warn(
                        "WireScope observer hook failed; Minecraft will continue",
                        _wirescope.WireScopeWarning,
                        stacklevel=2,
                    )
            mc._catalog_endpoint = (address, port, debug)
            mc._catalog_connection_factory = connection_factory
            if handshake:
                server_key = token_key or sandbox or f"{address}:{port}"
                mc._server_key = server_key
                resp = mc.authenticate(
                    server_key,
                    token_type=token_type,
                    pair=pair,
                    target=f"{address}:{port}",
                )
                origin = mc._origin
                origin_note = (
                    " [default]"
                    if build is None and (origin.x, origin.y, origin.z) == (200, 0, 200)
                    else ""
                )
                player_name = (
                    resp.get("player_name") if isinstance(resp, dict) else None
                )
                player_part = (
                    f", player={player_name}"
                    if isinstance(player_name, str) and player_name
                    else ""
                )
                print(
                    f"Connected to {address}:{port} "
                    f"(dimension={mc._dimension}, origin=({origin.x}, {origin.y}, {origin.z})"
                    f"{origin_note}{player_part})"
                )
                if sync_catalog:
                    try:
                        mc.sync_constants()
                    except _projection.CatalogProjectionError as exc:
                        warnings.warn(
                            _projection.format_warning(exc),
                            _projection.CatalogProjectionWarning,
                            stacklevel=2,
                        )
            mc._reconnect_active = bool(handshake)
            if runtime is not None and hasattr(runtime, "bind_client"):
                runtime.bind_client(mc)
            return mc
        except Exception:
            if mc is not None:
                try:
                    mc.close()
                except Exception:
                    pass
            elif runtime is not None:
                runtime.close()
            raise


def mcpy(func):
    # these will be created as global variable in module, so not good idea
    # func.__globals__['mc'] = Minecraft.create()
    func.__doc__ = ("_mcpy :" + func.__doc__) if func.__doc__ else "_mcpy "
    return func


if __name__ == "__main__":
    mc = Minecraft.create()
    mc.setBlock(0, 0, 0, "minecraft:stone")
    print(mc.getBlock(0, 0, 0))
