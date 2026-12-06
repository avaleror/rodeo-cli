"""CI rule: rodeo.lever must not import workshop modules."""
from __future__ import annotations

import ast
from pathlib import Path

import rodeo.lever

FORBIDDEN_PREFIXES = (
    "rodeo.profiles",
    "rodeo.workshop",
    "rodeo.portal",
    "rodeo.player",
    "rodeo.builder",
    "rodeo.content",
    "rodeo.story",
    "rodeo.labinabox",
    "rodeo.labinabox_host",
    "rodeo.fleet",
    "rodeo.mcp",
    "rodeo.commands",
    "rodeo.engine.runner",
    "rodeo.engine.rancher",
    "rodeo.engine.telco",
    "rodeo.engine.cluster",
    "rodeo.engine.labinabox_phase",
    "rodeo.inventory",  # workshop build_inventory projection
    "rodeo.providers",
)


def _imports_in(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                found.append(node.module)
            elif node.level:  # relative
                # Resolve relative imports inside rodeo.lever to absolute-ish names.
                pkg = "rodeo.lever"
                found.append(pkg)
    return found


def test_lever_package_does_not_import_workshop():
    root = Path(rodeo.lever.__file__).parent
    offenders: list[str] = []
    for path in sorted(root.rglob("*.py")):
        for mod in _imports_in(path):
            for bad in FORBIDDEN_PREFIXES:
                if mod == bad or mod.startswith(bad + "."):
                    offenders.append(f"{path.name}: import {mod}")
    assert offenders == [], "rodeo.lever imported workshop code:\n" + "\n".join(offenders)


def test_cli_registers_lever_lazily():
    import rodeo.cli as cli_mod

    assert cli_mod._COMMANDS["lever"] == ("lever_cmd", "lever_cmd")
