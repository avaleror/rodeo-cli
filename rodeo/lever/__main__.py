"""Internal entry: python -m rodeo.lever plan|apply|destroy STACK [--uri URI].

No `rodeo lever` group yet (D7): the verbs land in phase 4 on this reconciler.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .errors import LeverError


def main(argv: list[str] | None = None, backend=None, writer=None) -> int:
    """plan: exit 0 when every row is ok, 2 when something would change.
    apply, destroy: exit 0 when done. Any error: exit 1, nothing printed on stdout."""
    p = argparse.ArgumentParser(prog="python -m rodeo.lever")
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd, text in (("plan", "compare a stack with a libvirt host, read-only"),
                      ("apply", "bring the host to the stack"),
                      ("destroy", "remove everything that carries the stack's mark")):
        sp = sub.add_parser(cmd, help=text)
        sp.add_argument("stack")
        sp.add_argument("--uri", default="qemu:///system")
    args = p.parse_args(argv)

    from .apply import apply, destroy
    from .backend import LibvirtBackend
    from .plan import plan
    from .schema import load_stack
    from .writer import LibvirtWriter

    try:
        stack = load_stack(args.stack)
        backend = backend or LibvirtBackend(args.uri)
        if args.cmd == "plan":
            doc = plan(stack, backend)
        else:
            writer = writer or LibvirtWriter(args.uri)
            if args.cmd == "apply":
                doc = apply(stack, backend, writer, base_dir=Path(args.stack).resolve().parent)
            else:
                doc = destroy(stack, backend, writer)
    except (LeverError, OSError) as e:
        print(f"lever: {e}", file=sys.stderr)
        return 1
    print(json.dumps(doc, indent=2))
    if args.cmd == "plan":
        return 0 if all(r["state"] == "ok" for r in doc["rows"]) else 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
