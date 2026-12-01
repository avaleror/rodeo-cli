"""Operator secrets a lab-in-a-box plan may leave to lab-in-a-box itself.

On the lab-in-a-box platform a ``??key`` under ``lab_in_a_box`` without a value
is not an error. rodeo asks for it when someone can answer; an empty answer, or
no terminal, hands the placeholder to lab-in-a-box as written, which fills the
field from its own credential store or reports what is missing. Every other
placeholder, and every other platform, keeps rodeo's own rules.

An answer can be kept in one of three secrets files, read in this order of
precedence: the lab's own .rodeo-secrets.yaml, the user's ~/.rodeo/secrets.yaml,
and the host-wide /etc/rodeo/secrets.yaml, which only root writes.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.prompt import Prompt

console = Console()

PLATFORM = "lab-in-a-box"
SECTION = "lab_in_a_box"
NO_SAVE = "no"


def passed_through(path: str) -> bool:
    """Whether a placeholder at dotted config ``path`` reaches lab-in-a-box as written when it has no value."""
    return path == SECTION or path.startswith((SECTION + ".", SECTION + "["))


def section_keys(cfg: dict) -> list[str]:
    """The plain ``??key`` names still in ``cfg``'s lab_in_a_box section, each once, in the order found."""
    from .secretgen import _KEY_RE

    found: list[str] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, str):
            key = obj[2:] if obj.startswith("??") else ""
            if _KEY_RE.fullmatch(key) and key not in found:
                found.append(key)
        elif isinstance(obj, dict):
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for value in obj:
                walk(value)

    walk(cfg.get(SECTION))
    return found


def fill(obj: Any, answers: dict[str, str]) -> Any:
    """``obj`` with every ``??key`` string that ``answers`` names replaced by its value."""
    if isinstance(obj, str) and obj.startswith("??") and obj[2:] in answers:
        return answers[obj[2:]]
    if isinstance(obj, dict):
        return {k: fill(v, answers) for k, v in obj.items()}
    if isinstance(obj, list):
        return [fill(v, answers) for v in obj]
    return obj


def scopes(*, can_skip: bool) -> list[str]:
    """The places an answer can be kept: lab, user, system (root only), and not at all when ``can_skip``."""
    from .privilege import is_root

    out = ["lab", "user"] + (["system"] if is_root() else [])
    return out + ([NO_SAVE] if can_skip else [])


def save(key: str, value: str, scope: str, lab: Path) -> Path:
    """Keep ``key`` in the secrets file of ``scope`` (lab, user or system); return that file."""
    from .paths import rodeo_secrets_path, rodeo_system_secrets_path
    from .secretgen import append_lab_secret, append_secret

    if scope == "lab":
        return append_lab_secret(lab, key, value)
    path = rodeo_secrets_path() if scope == "user" else rodeo_system_secrets_path()
    append_secret(path, key, value)
    return path


def _ask_value(key: str) -> str:
    return Prompt.ask(
        f"Value for secret [bold]{key}[/bold] (Enter: leave it to lab-in-a-box)",
        password=True, default="", show_default=False,
    )


def _ask_scope(choices: list[str]) -> str:
    return Prompt.ask("Keep it for this lab, this user, the whole host, or not at all",
                      choices=choices, default="lab")


def ask(
    keys: list[str],
    lab: Path,
    *,
    can_skip: bool,
    ask_value: Callable[[str], str] = _ask_value,
    ask_scope: Callable[[list[str]], str] = _ask_scope,
) -> dict[str, str]:
    """Ask for each of ``keys``; keep each answer where the user says. Returns the keys answered.

    An empty answer leaves the key to lab-in-a-box. ``can_skip`` offers not
    keeping an answer at all (it is then used for this run only).
    """
    from .redact import register_secret

    choices = scopes(can_skip=can_skip)
    answers: dict[str, str] = {}
    for key in keys:
        value = ask_value(key)
        if not value:
            continue
        register_secret(value)
        answers[key] = value
        scope = ask_scope(choices)
        if scope != NO_SAVE:
            console.print(f"[green]✓[/green]  Saved {key} to {save(key, value, scope, lab)}")
    left = [k for k in keys if k not in answers]
    if left:
        note_passed_through(left)
    return answers


def note_passed_through(keys: list[str]) -> None:
    """Say which secrets go to lab-in-a-box unresolved."""
    console.print(f"[dim]Left to lab-in-a-box's credential store: {', '.join(keys)}[/dim]")


def resolve_for_deploy(cfg: dict, *, interactive: bool) -> dict:
    """``cfg`` with the lab_in_a_box secrets the user answers filled in (lab-in-a-box platform only).

    Without a terminal nothing is asked and every placeholder goes to
    lab-in-a-box as written.
    """
    from .config import lab_dir_of

    keys = section_keys(cfg) if cfg.get("type") == PLATFORM else []
    lab = lab_dir_of(cfg)
    if not keys or lab is None:
        return cfg
    if not interactive:
        note_passed_through(keys)
        return cfg
    return fill(cfg, ask(keys, Path(lab), can_skip=True))
