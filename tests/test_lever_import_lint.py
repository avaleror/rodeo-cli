"""rodeo.lever must not import any rodeo.* module outside rodeo.lever."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEVER = ROOT / "rodeo" / "lever"


def _imported(py: Path, root: Path = ROOT) -> list[str]:
    pkg = list(py.relative_to(root).with_suffix("").parts[:-1])
    names: list[str] = []
    for node in ast.walk(ast.parse(py.read_text(), filename=str(py))):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg[: len(pkg) - node.level + 1]
                names.append(".".join(base + ([node.module] if node.module else [])))
            else:
                names.append(node.module or "")
    return names


def _outside(name: str) -> bool:
    inside = name == "rodeo.lever" or name.startswith("rodeo.lever.")
    return (name == "rodeo" or name.startswith("rodeo.")) and not inside


def test_lever_imports_only_lever():
    files = sorted(LEVER.rglob("*.py"))
    assert files
    bad = [f"{py.relative_to(ROOT)}: {n}" for py in files for n in _imported(py) if _outside(n)]
    assert not bad, bad


def test_lint_catches_relative_escape(tmp_path):
    pkg = tmp_path / "rodeo" / "lever"
    pkg.mkdir(parents=True)
    bad = pkg / "x.py"
    bad.write_text("from .. import inventory\nfrom ..engine import libvirt\nfrom . import marks\n")
    assert [n for n in _imported(bad, tmp_path) if _outside(n)] == ["rodeo", "rodeo.engine"]
