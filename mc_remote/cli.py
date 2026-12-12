"""Installed command line surface for local project and token helpers.

``init`` prepares ignore rules for the local environment adapter and
disposable projection; ``forget`` removes only a locally stored token for
the selected target so a shared PC can re-pair as another player. Neither
command connects to a server or authenticates.
"""
import argparse

from .auth import _DEFAULT, forget_token
from .projection import init_project


def build_parser():
    parser = argparse.ArgumentParser(prog="mcremote")
    subparsers = parser.add_subparsers(dest="command", required=True)
    init = subparsers.add_parser(
        "init", help="prepare a project for local settings and catalog completion"
    )
    init.add_argument(
        "path",
        nargs="?",
        default=".",
        help="project root (default: current directory)",
    )
    forget = subparsers.add_parser(
        "forget",
        help="remove only the local saved token for a server (does not connect)",
    )
    forget.add_argument(
        "target",
        nargs="?",
        default=None,
        help="server host or host:port (default: MCREMOTE_API_HOST or localhost)",
    )
    forget.add_argument(
        "--port",
        type=int,
        default=None,
        help="server port (default: MCREMOTE_API_PORT or 25575)",
    )
    forget.add_argument(
        "--token-key",
        default=None,
        help="explicit local token key override",
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "init":
        path, changed = init_project(args.path)
        state = "updated" if changed else "already configured"
        print(f"{state}: {path}")
        return 0
    if args.command == "forget":
        server_key, removed = forget_token(
            _DEFAULT if args.target is None else args.target,
            _DEFAULT if args.port is None else args.port,
            token_key=args.token_key,
        )
        if removed:
            print(f"Removed saved token for {server_key}")
        else:
            print(f"No saved token for {server_key}")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
