"""A chapter's outline: its sections and the steps a student works through.

Track authors already split a chapter with top-level headings (``Title`` over
``=====``, or ``# Title``). This module reads that structure as it is, with
generic rules, so any rodeo track gets the cover / steps / wrap-up flow:

- the first section, when its heading is ``Chapter N: Name``: the cover;
- ``... credentials``: pinned at the top of the guide;
- ``Task N: ...`` / ``Step N: ...``: one step each;
- ``Bonus ...`` or ``... (optional)``: an optional step;
- ``Why ...``: the wrap-up ("why does this matter");
- ``More information`` / ``Learn more`` / ``Resources``: wrap-up links;
- anything else stays a plain section, in reading order.

Translated tracks keep the same structure under translated headings, so the
rules also know the words the translations use (Chinese, Japanese, Italian,
Portuguese, Spanish): ``第三章：名稱`` / ``第3章:名前`` / ``Capitolo 3:``,
``任務 1：`` / ``タスク1:`` / ``Attività 1:`` / ``Tarefa 1:``, and so on. Full
width colons and parentheses count like their ASCII forms.

A chapter with no task headings becomes one step holding all its sections.
Pure functions on the rendered Markdown (variables already substituted); the
browser turns each section's Markdown into HTML.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

KINDS = ("cover", "credentials", "task", "optional", "why", "more", "section")

_TAG = re.compile(r"<[^>]+>")
_FENCE = re.compile(r"^\s*(```|~~~)")
_SETEXT_H1 = re.compile(r"^=+\s*$")
_ATX_H1 = re.compile(r"^#(?!#)\s+(.+?)\s*#*\s*$")
# Leading emoji, pictographs, variation selectors, punctuation: anything up to
# the first letter or digit.
_LEADING_SYMBOLS = re.compile(r"^[^\w(]+", re.UNICODE)
_SEP = r"[:：.\-–—]"  # full width colon too (Chinese, Japanese)
_CHAPTER = re.compile(rf"^(?:chapter|capitolo|cap[ií]tulo)\s+(\d+)\s*{_SEP}\s*(.+)$", re.I)
# 第三章：閃電崩盤 / 第 6 章：… / 第3章:フラッシュ・クラッシュ
_CHAPTER_CJK = re.compile(rf"^第\s*(\d+|[〇零一二两兩三四五六七八九十]+)\s*章\s*(?:{_SEP}|、)?\s*(.+)$")
_NUMBERED = re.compile(
    rf"^(?:task|step|exercise|part"
    rf"|attivit[àa]|compito|esercizio|passo|passaggio"   # Italian (passo: also Portuguese)
    rf"|tarefa|etapa|exerc[ií]cio"                       # Portuguese
    rf"|tarea|paso|ejercicio)"                           # Spanish
    rf"\s+(\d+)\s*{_SEP}?\s*(.*)$", re.I)
_NUMBERED_CJK = re.compile(rf"^(?:任務|任务|步驟|步骤|練習|练习|タスク|ステップ|課題|演習)\s*(\d+)\s*{_SEP}?\s*(.*)$")
# What marks a step optional, inside a trailing parenthesis: "(optional)",
# "(facoltativo, per i curiosi)", "（選做）", "(オプション、…)", "（…、任意）".
# A CJK marker must be a whole item of the list: 任意 alone means "optional",
# but "(名前は任意)" is "any name".
# A Latin-script marker must open the parenthesis ("(optional, for the curious)") or be a
# whole item of it ("(advanced, optional)"), so "(TLS optional)" stays a numbered task.
_LATIN_OPT = r"(?:optional|facoltativ[oaie]|opzional[ei]|opcional(?:es)?)"
_OPTIONAL_WORDS = (rf"(?<=[(（])\s*{_LATIN_OPT}\b"
                   rf"|(?<=[,，、])\s*{_LATIN_OPT}\s*(?=[)）,，、])"
                   r"|(?<=[(（、，,\s])(?:選做|選用|选做|选用|任意|オプション)(?=[)）、，,\s])")
_OPTIONAL_PAREN = re.compile(rf"\s*[(（][^)）]*(?:{_OPTIONAL_WORDS})[^)）]*[)）]\s*$", re.I)
_OPTIONAL = re.compile(
    rf"^(?:(?:esercitazion[ei]|eserciz[io]|exerc[ií]cios?|treinos?|ejercicios?)\s+)?b[oô]nus\b"
    # Bonus Drill / Esercitazione bonus / Exercícios Bônus / Treinos Bônus
    rf"|^(?:加碼|加码|ボーナス)"
    rf"|[(（][^)）]*(?:{_OPTIONAL_WORDS})", re.I)
_CREDENTIALS = re.compile(r"\b(?:credentials|credenziali|credenciais|credenciales)\b"
                          r"|登入憑證|登入資訊|登录凭证|認証情報", re.I)
_WHY = re.compile(r"^¿?(?:why|perch[ée]|por\s+qu[eé]|porqué|porque\s+[ée]\s+que)\b|^(?:為什麼|为什么|なぜ)", re.I)
_MORE = re.compile(
    r"^(?:more information|learn more|further reading|resources|references"
    r"|maggiori informazioni|ulteriori informazioni|per saperne di pi[uù]"
    r"|mais informa[çc][õo]es|saiba mais|m[aá]s informaci[oó]n|para saber m[aá]s)\b"
    r"|^(?:更多資訊|更多信息|延伸閱讀|延伸阅读|參考資料|参考|詳細情報)", re.I)

_CJK_DIGITS = {"〇": 0, "零": 0, "一": 1, "二": 2, "两": 2, "兩": 2, "三": 3, "四": 4,
               "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _number(text: str) -> int:
    """``3`` / ``三`` / ``十二`` / ``二十`` -> int (Chinese numerals up to 99)."""
    if text.isdigit():
        return int(text)
    if "十" in text:
        tens, _, ones = text.partition("十")
        return _CJK_DIGITS.get(tens, 1) * 10 + _CJK_DIGITS.get(ones, 0)
    n = 0
    for ch in text:  # 〇一 style digit by digit
        n = n * 10 + _CJK_DIGITS[ch]
    return n


def _match_chapter(title: str) -> tuple[int, str] | None:
    m = _CHAPTER.match(title) or _CHAPTER_CJK.match(title)
    return (_number(m.group(1)), m.group(2).strip()) if m else None


def _match_numbered(title: str) -> re.Match | None:
    return _NUMBERED.match(title) or _NUMBERED_CJK.match(title)


@dataclass(frozen=True)
class Section:
    kind: str
    title: str          # heading without leading symbols ("" for a chapter with no headings)
    name: str           # what the student reads in the rail: "Verify the operating system image"
    number: int | None  # "Task 2" -> 2
    markdown: str       # the section's body, heading excluded

    def as_dict(self) -> dict:
        return {"kind": self.kind, "title": self.title, "name": self.name,
                "number": self.number, "markdown": self.markdown}


def clean_title(text: str) -> str:
    """``⚡ Chapter 3: The Flash Crash`` -> ``Chapter 3: The Flash Crash`` (tags dropped too)."""
    text = html.unescape(_TAG.sub("", text))
    return _LEADING_SYMBOLS.sub("", text.strip()).strip()


def chapter_name(title: str) -> tuple[int | None, str]:
    """(number, name) from a chapter title: ``Chapter 3: The Flash Crash`` -> (3, 'The Flash Crash').

    Translated titles too: ``第三章：閃電崩盤`` -> (3, '閃電崩盤'), ``第1章:到着`` -> (1, '到着')."""
    t = clean_title(title)
    return _match_chapter(t) or (None, t)


def split_h1(markdown: str) -> tuple[str, list[tuple[str, str]]]:
    """(text before the first heading, [(heading, body), ...]) on top-level headings only."""
    lines = markdown.split("\n")
    preamble: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    in_fence = False
    i = 0
    while i < len(lines):
        line = lines[i]
        heading = None
        if _FENCE.match(line):
            in_fence = not in_fence
        elif not in_fence:
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if line.strip() and _SETEXT_H1.match(nxt) and not line.lstrip().startswith(("<", "|", "-", "*", ">")):
                heading = line.strip()
                i += 1  # skip the ===== line
            else:
                m = _ATX_H1.match(line)
                if m:
                    heading = m.group(1)
        if heading is not None:
            sections.append((heading, []))
        elif sections:
            sections[-1][1].append(line)
        else:
            preamble.append(line)
        i += 1
    return "\n".join(preamble).strip("\n"), [(h, "\n".join(b).strip("\n")) for h, b in sections]


def classify(title: str, *, first: bool) -> tuple[str, int | None, str]:
    """(kind, number, name) for one heading."""
    t = clean_title(title)
    if first and _match_chapter(t):
        return "cover", None, chapter_name(t)[1]
    if _CREDENTIALS.search(t):
        return "credentials", None, t
    m = _match_numbered(t)
    if _OPTIONAL.search(t):
        name = m.group(2) if m and m.group(2) else t
        return "optional", None, _OPTIONAL_PAREN.sub("", name).strip() or t
    if m:
        return "task", int(m.group(1)), (m.group(2) or t).strip()
    if _WHY.match(t):
        return "why", None, t
    if _MORE.match(t):
        return "more", None, t
    return "section", None, t


def outline(markdown: str) -> dict:
    """Sections and steps of one rendered chapter.

    ``steps`` lists, per step, the indexes of its sections: one per task or
    optional section; or, when the chapter has none, a single step with every
    section that is not the cover, credentials or wrap-up.
    """
    preamble, parts = split_h1(markdown)
    sections: list[Section] = []
    for i, (heading, body) in enumerate(parts):
        kind, number, name = classify(heading, first=(i == 0))
        sections.append(Section(kind, clean_title(heading), name, number, body))
    if not sections:
        sections.append(Section("section", "", "", None, preamble))
        preamble = ""
    elif preamble.strip():
        # Text before the first heading (often a variable seed line) joins the first section.
        s0 = sections[0]
        sections[0] = Section(s0.kind, s0.title, s0.name, s0.number, preamble + "\n\n" + s0.markdown)

    steps: list[dict] = []
    pending: list[int] = []  # plain sections wait for the step they introduce
    for i, s in enumerate(sections):
        if s.kind == "section":
            pending.append(i)
        elif s.kind in ("task", "optional"):
            steps.append({"kind": s.kind, "name": s.name, "number": s.number, "sections": [*pending, i]})
            pending = []
    if not steps:
        steps = [{"kind": "task", "name": "", "number": 1, "sections": pending or [len(sections) - 1]}]
    elif pending:
        steps[-1]["sections"].extend(pending)  # trailing plain sections close the last step
    return {"sections": [s.as_dict() for s in sections], "steps": steps}
