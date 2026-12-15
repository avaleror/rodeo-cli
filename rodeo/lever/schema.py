"""Validate lever documents against the v0.2 JSON Schemas and load stack files."""
from __future__ import annotations

import json
from collections import Counter
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

from .errors import LeverSchemaError

KINDS = ("stack", "inventory", "plan")
_validators: dict[str, Any] = {}


def _validator(kind: str):
    if kind not in KINDS:
        raise LeverSchemaError(f"unknown schema kind: {kind}")
    if kind not in _validators:
        try:
            from jsonschema import Draft202012Validator
        except ImportError as e:
            raise LeverSchemaError("lever needs jsonschema to check its documents: "
                                   "pip install 'rodeo-cli[lever]'") from e

        text = files("rodeo").joinpath(f"data/schema/{kind}.schema.json").read_text()
        _validators[kind] = Draft202012Validator(json.loads(text))
    return _validators[kind]


def validate(kind: str, doc: Any) -> dict:
    """Return *doc* if it matches the *kind* schema, else raise LeverSchemaError."""
    if not isinstance(doc, dict):
        raise LeverSchemaError(f"{kind}: document must be an object")
    errors = sorted(_validator(kind).iter_errors(doc), key=lambda e: list(map(str, e.path)))
    if not errors:
        return doc
    lines = [f"{'.'.join(map(str, e.path)) or '$'}: {e.message}" for e in errors[:8]]
    if len(errors) > 8:
        lines.append(f"(+{len(errors) - 8} more)")
    raise LeverSchemaError(f"{kind} is invalid: " + "; ".join(lines))


def _dupes(names: list[str]) -> list[str]:
    return sorted(n for n, count in Counter(names).items() if count > 1)


def load_stack(path: str | Path) -> dict:
    """Read a stack from YAML or JSON, validate it, then run the cross-reference checks."""
    path = Path(path)
    text = path.read_text()
    try:
        doc = json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)
    except (ValueError, yaml.YAMLError) as e:
        raise LeverSchemaError(f"{path}: cannot parse: {e}") from e
    return check_stack(doc, str(path))


def check_stack(doc: Any, where: str = "stack") -> dict:
    """Validate a stack document, then run the cross-reference checks the schema cannot."""
    validate("stack", doc)
    problems = []
    if doc["v"] == "0.2":
        for vm in doc["vms"]:
            new = sorted({"iothread", "clock", "description"} & vm.keys()
                         | {k for d in vm["disks"] for k in ("cache", "io") if k in d})
            if new:
                problems.append(f"vm {vm['name']}: {', '.join(new)} need v 0.3")
        for net in doc["networks"]:
            new = sorted({"domain", "dns_hosts"} & net.keys())
            if new:
                problems.append(f"network {net['name']}: {', '.join(new)} need v 0.3")
    if doc["v"] in ("0.2", "0.3"):
        for vm in doc["vms"]:
            new = sorted({"start", "serial_log"} & vm.keys()
                         | {f"nic {n['name']} model" for n in vm["nics"] if "model" in n})
            if new:
                problems.append(f"vm {vm['name']}: {', '.join(new)} need v 0.4")
    if doc["v"] in ("0.2", "0.3", "0.4"):
        for vm in doc["vms"]:
            new = sorted({"reconcile", "tpm"} & vm.keys())
            if new:
                problems.append(f"vm {vm['name']}: {', '.join(new)} need v 0.5")
    for vm in doc["vms"]:
        for d in vm["disks"]:
            if d.get("io") == "native" and d.get("cache", "none") not in ("none", "directsync"):
                problems.append(f"vm {vm['name']} disk {d['name']}: io native needs cache "
                                "none or directsync")
    for net in doc["networks"]:
        if "dns_hosts" in net and "domain" not in net:
            problems.append(f"network {net['name']}: dns_hosts needs domain")
        if "domain" in net:
            ips: dict[str, set[str]] = {}
            for vm in doc["vms"]:
                for nic in vm["nics"]:
                    if nic["network"] == net["name"] and "ip" in nic:
                        ips.setdefault(f"{vm['name']}.{net['domain']}", set()).add(nic["ip"])
            for h in net.get("dns_hosts", []):
                ips.setdefault(h["hostname"], set()).add(h["ip"])
            for name in sorted(n for n, found in ips.items() if len(found) > 1):
                problems.append(f"network {net['name']}: {name} points at "
                                f"{', '.join(sorted(ips[name]))}")
    if d := _dupes([vm["name"] for vm in doc["vms"]]):
        problems.append(f"duplicate vm names: {', '.join(d)}")
    if d := _dupes([n["name"] for n in doc["networks"]]):
        problems.append(f"duplicate network names: {', '.join(d)}")
    nets = {n["name"] for n in doc["networks"]}
    for net in doc["networks"]:
        if len(f"{doc['name']}-{net['name']}") > 64:
            problems.append(f"network {net['name']}: name over 64 chars, use a shorter stack name")
    for vm in doc["vms"]:
        if len(vm.get("domain") or f"{doc['name']}-{vm['name']}") > 64:
            problems.append(f"vm {vm['name']}: domain name over 64 chars, set domain:")
        if d := _dupes([n["name"] for n in vm["nics"]]):
            problems.append(f"vm {vm['name']}: duplicate nic names: {', '.join(d)}")
        if d := _dupes([k["name"] for k in vm["disks"]]):
            problems.append(f"vm {vm['name']}: duplicate disk names: {', '.join(d)}")
        if d := _dupes([str(n["boot"]) for n in vm["nics"] if "boot" in n]):
            problems.append(f"vm {vm['name']}: duplicate nic boot orders: {', '.join(d)}")
        for nic in vm["nics"]:
            if nic["network"] not in nets:
                problems.append(
                    f"vm {vm['name']} nic {nic['name']}: unknown network {nic['network']}"
                )
    if problems:
        raise LeverSchemaError(f"{where}: " + "; ".join(problems))
    return doc
