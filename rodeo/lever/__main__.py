"""Internal entry: python -m rodeo.lever plan STACK [--uri URI]. No `rodeo lever` group yet (D7)."""
from __future__ import annotations

import argparse
import json
import sys

from .errors import LeverError


def main(argv: list[str] | None = None, backend=None) -> int:
    """Print the plan JSON. Exit 0 when every row is ok, 2 when something would change, 1 on error."""
    p = argparse.ArgumentParser(prog="python -m rodeo.lever")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("plan", help="compare a stack with a libvirt host, read-only")
    sp.add_argument("stack")
    sp.add_argument("--uri", default="qemu:///system")
    args = p.parse_args(argv)

    from .backend import LibvirtBackend
    from .plan import plan
    from .schema import load_stack

    try:
        doc = plan(load_stack(args.stack), backend or LibvirtBackend(args.uri))
    except (LeverError, OSError) as e:
        print(f"lever: {e}", file=sys.stderr)
        return 1
    print(json.dumps(doc, indent=2))
    return 0 if all(r["state"] == "ok" for r in doc["rows"]) else 2


if __name__ == "__main__":
    sys.exit(main())
