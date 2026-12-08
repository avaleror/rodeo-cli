"""Workshop story rendering — languages and story variants via rmstory.

The lab/config dir owns the narrative in ``story/``:

  story/*.md       rmstory-tagged markdown sources (authored in English)
  story/stories/   story-variant indexes, one ``<id>.yaml`` per variant
  story/strings/   the translation store (rmstory's filesystem backend)

``rodeo story render`` drives the ``rmstory`` CLI (the public surface of the
rmstory system package — see rodeo/storydeps.py) in two steps: translate the
sources to the requested language, then assemble the requested story variant.
The result is Jinja-rendered with deployment facts from the plan/inventory
(:func:`story_facts`), so one story source serves every topology.

Authoring rule for facts: put Jinja expressions inside invariant spans —
``<span no>{{ rancher_url }}</span>`` — so translation never touches them
(rmstory never translates ``no`` spans).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .config import ConfigError
from .inventory import build_inventory, harvester_vm_names
from .storydeps import INSTALL_HINT

# Sources are authored in this language; translation runs only when the
# requested language differs.
SOURCE_LANGUAGE = "en"


def story_dir(cfg: dict) -> Path | None:
    """The lab's story/ directory, or None when the lab has no narrative. Without one, an
    rmstory ``content:`` fetched by ``rodeo content apply`` (see :mod:`rodeo.content`).

    Prefers cfg["config_dir"]; falls back to the detected lab dir so the
    command works from inside a lab that has a plan but no definition.yaml
    (config_dir is only auto-set when a definition exists).
    """
    root = cfg.get("config_dir")
    if not root:
        from .config import find_lab_dir

        detected = find_lab_dir()
        root = str(detected) if detected else None
    if not root:
        return None
    candidate = Path(root) / "story"
    if candidate.is_dir():
        return candidate
    from .content import content_root, content_spec

    spec = content_spec(cfg)
    fetched = content_root(Path(root), spec) if spec and spec["format"] == "rmstory" else None
    return fetched if fetched is not None and fetched.is_dir() else None


def story_facts(cfg: dict) -> dict:
    """Deployment facts exposed to story templates.

    Keep this dict stable — it is the contract story authors write against.
    """
    net = cfg.get("network", {})
    vip = net.get("vip", "")
    rancher_ip = net.get("rancher_ip", "")
    nodeport = int(net.get("rancher_nodeport", 30002))
    try:
        vm_nodes = build_inventory(cfg).get("vm_nodes", [])
        vms = {n["name"]: {"ip": n.get("ip", "")} for n in vm_nodes}
    except Exception:
        vms = {
            name: {"ip": spec.get("ip", "")}
            for name, spec in cfg.get("vms", {}).items()
            if isinstance(spec, dict)
        }
    story_cfg = cfg.get("story", {}) if isinstance(cfg.get("story"), dict) else {}
    plan_vms = cfg.get("vms", {})
    harvester_nodes = harvester_vm_names(cfg)
    has_rancher = "rancher" in plan_vms or any(
        isinstance(c, dict) and c.get("name") == "rancher"
        for c in cfg.get("components", [])
    )
    edge_nodes = [
        {"name": n, "ip": spec.get("ip", "—"), "mac": spec.get("mac", "—")}
        for n, spec in sorted(plan_vms.items())
        if n.startswith("edge") and isinstance(spec, dict)
    ]
    return {
        "name": cfg.get("name", ""),
        "type": cfg.get("type", ""),
        "deployment_target": cfg.get("deployment_target", "baremetal"),
        "language": story_cfg.get("language", SOURCE_LANGUAGE),
        "vip": vip,
        "harvester_url": f"https://{vip}" if vip else "",
        "rancher_ip": rancher_ip,
        "rancher_nodeport": nodeport,
        "rancher_url": f"https://{rancher_ip}:{nodeport}" if rancher_ip else "",
        "dns_domain": net.get("dns_domain", ""),
        "gateway": net.get("gateway", ""),
        "vms": vms,
        "vm_names": list(vms),
        "credentials": cfg.get("credentials", {}),
        # Topology flags for {% if %} blocks in story templates.
        "has_harvester": bool(harvester_nodes),
        "has_rancher": has_rancher,
        "harvester_nodes": harvester_nodes,
        "ssh_target": harvester_nodes[0] if harvester_nodes else next(iter(plan_vms), "rancher"),
        "edge_nodes": edge_nodes,
        "alien_geeko_fleet_name": cfg.get("alien_geeko", {}).get("fleet_name", "alien-geeko"),
        "alien_geeko_target_labels_str": "  ".join(
            f"{k}={v}"
            for k, v in cfg.get("alien_geeko", {}).get(
                "target_labels", {"demo": "true", "edge-type": "x86-cluster"}
            ).items()
        ),
    }


def _engine_settings(cfg: dict, story_cfg: dict) -> tuple[str, dict | None]:
    """The plan's story.engine and story.engine_env, only in a trusted lab.

    engine_env goes into the rmstory process environment (LD_PRELOAD would run
    code), so a cloned or changed lab gets neither; --engine still works.
    """
    from .config import LAB_TRUSTED_KEY

    if cfg.get(LAB_TRUSTED_KEY) is not True:
        return "", None
    return str(story_cfg.get("engine") or ""), story_cfg.get("engine_env")


def _check_store(story_root: Path) -> None:
    """rmstory writes translations into story/strings: never through a symlink
    (the lab hash skips that path, so a link there could point anywhere)."""
    for p in (story_root, story_root / "strings", story_root / "stories"):
        if p.is_symlink():
            raise ConfigError(f"{p} is a symlink: rmstory would write through it")


def _rmstory_bin() -> str:
    binary = shutil.which("rmstory")
    if not binary:
        raise ConfigError(f"the 'rmstory' command is not installed — {INSTALL_HINT}")
    return binary


def _rmstory_env(story_root: Path, engine_env: dict | None) -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("RMSTORY_STORIES_PATH", str(story_root / "stories"))
    env.setdefault("RMSTORY_STRINGS_PATH", str(story_root / "strings"))
    for key, value in (engine_env or {}).items():
        if value:
            env[str(key)] = str(value)
    return env


def _run_rmstory(args: list[str], env: dict[str, str]) -> None:
    cmd = [_rmstory_bin(), *args]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if r.returncode != 0:
        detail = (r.stderr or r.stdout).strip().splitlines()
        tail = "\n".join(detail[-6:])
        raise ConfigError(f"rmstory {args[0]} failed (exit {r.returncode}):\n{tail}")


def render_story(
    cfg: dict,
    *,
    language: str | None = None,
    story_id: str | None = None,
    engine: str | None = None,
    root: Path | None = None,
) -> str:
    """Return the rendered workshop hand-out for this lab (from *root* when given, else
    :func:`story_dir`).

    Precedence for the knobs: explicit argument > plan ``story:`` block >
    defaults (source language, all spans, no machine translation).
    """
    story_cfg = cfg.get("story", {}) if isinstance(cfg.get("story"), dict) else {}
    language = (language or story_cfg.get("language") or SOURCE_LANGUAGE).strip()
    story_id = story_id or story_cfg.get("id") or ""
    plan_engine, engine_env = _engine_settings(cfg, story_cfg)
    engine = engine or plan_engine

    root = root or story_dir(cfg)
    if root is None:
        raise ConfigError(
            "this lab has no story/ directory — create <lab>/story/ with "
            "rmstory-tagged markdown (plus story/stories/ for variants); "
            "see docs/reference/plan.md#story"
        )
    sources = sorted(root.glob("*.md"))
    if not sources:
        raise ConfigError(f"no story sources found: {root}/*.md is empty")

    env = _rmstory_env(root, engine_env)
    if language != SOURCE_LANGUAGE:
        _check_store(root)

    with tempfile.TemporaryDirectory(prefix="rodeo-story-") as tmp:
        tmp_path = Path(tmp)

        files = [str(p) for p in sources]
        if language != SOURCE_LANGUAGE:
            files = _translate_files(files, language, engine, env, tmp_path)

        if story_id:
            out_file = tmp_path / "assembled.md"
            _run_rmstory(["story", *files, "--story", story_id, "--out", str(out_file)], env)
            text = out_file.read_text()
        else:
            text = "\n".join(Path(f).read_text() for f in files)

    return render_facts(text, cfg)


def _translate_files(
    files: list[str], language: str, engine: str, env: dict[str, str], tmp_path: Path
) -> list[str]:
    """Translate tagged sources via the rmstory CLI; return the translated copies."""
    out_dir = tmp_path / "translated"
    out_dir.mkdir()
    args = ["translate", *files, "--to", language, "--out", str(out_dir)]
    if engine:
        args += ["--engine", engine]
    _run_rmstory(args, env)
    translated = sorted(out_dir.glob("*.md"))
    if not translated:
        raise ConfigError(
            f"rmstory translate produced no files in {out_dir} — "
            "check the story sources and translation store"
        )
    return [str(p) for p in translated]


def _success_source(cfg: dict) -> Path | None:
    """The success-screen story source: lab override, else the bundled profile one."""
    root = story_dir(cfg)
    if root is not None and (root / "success.md").is_file():
        return root / "success.md"
    profile_type = str(cfg.get("type") or "").strip()
    if not profile_type:
        return None
    bundled = Path(__file__).parent / "data" / "platforms" / profile_type / "success.md"
    return bundled if bundled.is_file() else None


def render_success_story(cfg: dict) -> str | None:
    """The narrative part of the success screen, translated when configured.

    Returns None when neither the lab nor the profile ships a success.md
    (callers fall back to the RodeoProfile.success_* hooks). Never raises for
    translation problems — the payoff screen must render, so a failed or
    unavailable translation degrades to the English source.
    """
    source = _success_source(cfg)
    if source is None:
        return None

    story_cfg = cfg.get("story", {}) if isinstance(cfg.get("story"), dict) else {}
    language = (story_cfg.get("language") or SOURCE_LANGUAGE).strip()
    text = source.read_text()

    if language != SOURCE_LANGUAGE:
        root = story_dir(cfg)
        try:
            if root is None:
                raise ConfigError(
                    "translation needs a lab story/ dir for the strings store"
                )
            plan_engine, engine_env = _engine_settings(cfg, story_cfg)
            env = _rmstory_env(root, engine_env)
            with tempfile.TemporaryDirectory(prefix="rodeo-success-") as tmp:
                tmp_path = Path(tmp)
                # Translate a copy so a bundled (read-only) source never gets touched.
                work = tmp_path / source.name
                work.write_text(text)
                (translated,) = _translate_files(
                    [str(work)], language, plan_engine, env, tmp_path
                )
                text = Path(translated).read_text()
        except ConfigError:
            pass  # degrade to the English source

    return _strip_spans(render_facts(text, cfg))


def _strip_spans(text: str) -> str:
    """Drop rmstory span markup for terminal output (Rich prints tags literally)."""
    import re

    return re.sub(r"</?span[^>]*>", "", text)


def render_facts(text: str, cfg: dict) -> str:
    """Substitute {{ fact }} placeholders in *text* with :func:`story_facts`; fail closed on
    unknown names. Raises ConfigError when the sandbox blocks the template."""
    if "{{" not in text and "{%" not in text:
        return text
    import jinja2

    from .config import sandboxed_jinja_env

    # Story text comes from a lab or workshop repo: sandboxed, like plan templates.
    env = sandboxed_jinja_env()
    try:
        return env.from_string(text).render(**story_facts(cfg))
    except jinja2.exceptions.SecurityError as exc:
        raise ConfigError(f"story template blocked by the sandbox: {exc}")
    except OverflowError as exc:
        raise ConfigError(f"story template range too large: {exc}")
    except jinja2.UndefinedError as exc:
        raise ConfigError(
            f"story references an unknown deployment fact: {exc.message}\n"
            "Available facts: " + ", ".join(sorted(story_facts(cfg)))
        )
    except jinja2.TemplateSyntaxError as exc:
        raise ConfigError(f"story template syntax error (line {exc.lineno}): {exc.message}")
