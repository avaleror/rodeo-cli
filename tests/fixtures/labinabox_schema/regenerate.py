#!/usr/bin/env python3
"""Regenerate schema.json from a lab-in-a-box checkout.

    python3 tests/fixtures/labinabox_schema/regenerate.py <lab-in-a-box checkout>

Run it against the lab-in-a-box release rodeo deploys (the highest version tag
when rodeo/labinabox_host.py:LIAB_REF is "latest") whenever a new one ships.
schema.json is what the tests use offline; with RODEO_LABINABOX_CONTRACT naming a
checkout they call snapshot() on it instead (tests/conftest.py), as CI does with
the latest release.
The snapshot holds field names and which common/node fields are required — enough
for tests/test_labinabox_platform.py to catch rodeo emitting a lab.json field that
lab-in-a-box doesn't know, or leaving out one it requires.
"""
import json
import subprocess
import sys
from pathlib import Path

ADDONS = ("smlm", "client_registration")


def _schema(checkout: Path, *args: str) -> dict:
    out = subprocess.run([sys.executable, str(checkout / "scripts" / "lab_schema"), *args],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def _installer(checkout: Path, addon: str) -> Path:
    plain = checkout / "scripts" / f"install_{addon}"
    return plain if plain.is_file() else plain.with_name(f"install_{addon}.py")


def snapshot(checkout: Path) -> dict:
    """The schema of a lab-in-a-box checkout, in the form schema.json stores."""
    base = _schema(checkout, "--base", "json")["sections"]
    return {
        "common": sorted(f["name"] for f in base["common"]["fields"]),
        "nodes": sorted(f["name"] for f in base["nodes"]["fields"]),
        "kclusters": sorted(f["name"] for f in base["kclusters"]["fields"]),
        "required": {
            section: sorted(f["name"] for f in base[section]["fields"] if f.get("required"))
            for section in ("common", "nodes")
        },
        "addons": {
            addon: sorted(f["name"] for f in _schema(checkout, str(_installer(checkout, addon)), "json")["fields"])
            for addon in ADDONS
        },
    }


def main() -> None:
    out = Path(__file__).with_name("schema.json")
    out.write_text(json.dumps(snapshot(Path(sys.argv[1]).resolve()), indent=1) + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
