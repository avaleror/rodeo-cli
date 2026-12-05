"""Chapter outline: sections and steps read from the track's own headings."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from rodeo.player.outline import chapter_name, classify, clean_title, outline, split_h1

CHAPTER = """[[ seed line ]]

⚡ Chapter 3: The Flash Crash
=============================

<div class="story">The markets are melting down.</div>

## Your objectives

1. Verify the image

\U0001F510 Login Credentials
====================

Username: admin

What is a VM image?
===================

Background before the first task.

\U0001F4C0 Task 1: Verify the operating system image
================================================

```txt
Not a heading
=============
# not a heading either
```

\U0001F680 Task 2: Provision the calculation engine
===============================================

Create it.

# Task 3: Access the Web Console

Open the console.

\U0001F3CB️ Bonus Drills: see through the abstraction (optional, for the curious)
============================================================

kubectl get vm

\U0001F4BC Why does this matter?
=========================

Business value.

\U0001F4DA More information
===================

- a link
"""


def test_titles_lose_leading_emoji_and_tags():
    assert clean_title("⚡ Chapter 3: The Flash Crash") == "Chapter 3: The Flash Crash"
    assert clean_title('<span id="a" lang="en">\U0001F3E6 Chapter 1: The Arrival</span>') == "Chapter 1: The Arrival"
    assert chapter_name('<span lang="en">⚡ Chapter 3: The Flash Crash</span>') == (3, "The Flash Crash")
    assert chapter_name("Getting started") == (None, "Getting started")


def test_split_ignores_headings_inside_code_and_lower_levels():
    pre, parts = split_h1(CHAPTER)
    assert pre == "[[ seed line ]]"
    titles = [clean_title(h) for h, _ in parts]
    assert titles[0] == "Chapter 3: The Flash Crash"
    assert "Not a heading" not in titles and "not a heading either" not in titles
    assert "Your objectives" not in titles  # an h2 stays inside the cover
    assert "Task 3: Access the Web Console" in titles  # ATX h1 counts


@pytest.mark.parametrize("title,first,want", [
    ("Chapter 2: The Divide", True, ("cover", None, "The Divide")),
    ("Chapter 2: The Divide", False, ("section", None, "Chapter 2: The Divide")),
    ("\U0001F510 Login Credentials", False, ("credentials", None, "Login Credentials")),
    ("Task 4: Build a storage class", False, ("task", 4, "Build a storage class")),
    ("Step 2 - Open the UI", False, ("task", 2, "Open the UI")),
    ("Bonus Drill: validate storage (optional)", False, ("optional", None, "Bonus Drill: validate storage")),
    ("Task 5: Extra mile (optional)", False, ("optional", None, "Extra mile")),
    ("Task 2: Configure ingress (TLS optional)", False, ("task", 2, "Configure ingress (TLS optional)")),
    ("Task 1 - Review (see optional section below)", False, ("task", 1, "Review (see optional section below)")),
    ("Task 3: Tune it (advanced, optional)", False, ("optional", None, "Tune it")),
    ("Porque o cluster precisa de etcd", False, ("section", None, "Porque o cluster precisa de etcd")),
    ("Why does this matter?", False, ("why", None, "Why does this matter?")),
    ("More information", False, ("more", None, "More information")),
    ("What is Longhorn?", False, ("section", None, "What is Longhorn?")),
])
def test_classify(title, first, want):
    assert classify(title, first=first) == want


def test_outline_kinds_and_steps():
    o = outline(CHAPTER)
    kinds = [s["kind"] for s in o["sections"]]
    assert kinds == ["cover", "credentials", "section", "task", "task", "task", "optional", "why", "more"]
    assert o["sections"][0]["markdown"].startswith("[[ seed line ]]")  # preamble joins the first section
    assert "Not a heading" in o["sections"][3]["markdown"]
    steps = o["steps"]
    assert [(s["kind"], s["number"], s["name"]) for s in steps] == [
        ("task", 1, "Verify the operating system image"),
        ("task", 2, "Provision the calculation engine"),
        ("task", 3, "Access the Web Console"),
        ("optional", None, "Bonus Drills: see through the abstraction"),
    ]
    assert steps[0]["sections"] == [2, 3]  # the background section introduces task 1


def test_a_chapter_without_task_headings_is_one_step():
    o = outline("Closing words\n=============\n\nThanks.\n\nNext steps\n==========\n\nMore.\n")
    assert [s["kind"] for s in o["sections"]] == ["section", "section"]
    assert o["steps"] == [{"kind": "task", "name": "", "number": 1, "sections": [0, 1]}]


def test_a_chapter_with_no_headings_at_all_is_one_step():
    o = outline("Just some text.\n")
    assert o["sections"][0]["markdown"] == "Just some text."
    assert o["steps"][0]["sections"] == [0]


# Headings as the suse-virt-rodeo translations write them (zh-TW, ja, it and
# pt-BR branches); es and pt-PT have no branch yet and follow the same words.
@pytest.mark.parametrize("title,want", [
    ("⚡ 第三章：閃電崩盤", (3, "閃電崩盤")),
    ("第 6 章：難以想像的錯誤", (6, "難以想像的錯誤")),
    ("第十章：十", (10, "十")),
    ("第十一章：A", (11, "A")),
    ("第二十章：B", (20, "B")),
    ("第3章:フラッシュ・クラッシュ", (3, "フラッシュ・クラッシュ")),
    ("第一章　到着", (1, "到着")),
    ('<span lang="ja">🏦 第1章:到着</span>', (1, "到着")),
    ("⚡ Capitolo 3: Il Flash Crash", (3, "Il Flash Crash")),
    ("Capítulo 3: O Crash Relâmpago", (3, "O Crash Relâmpago")),
    ("第三者の視点", (None, "第三者の視点")),
])
def test_chapter_name_translated(title, want):
    assert chapter_name(title) == want


@pytest.mark.parametrize("title,first,want", [
    # zh-TW
    ("⚡ 第三章：閃電崩盤", True, ("cover", None, "閃電崩盤")),
    ("🔐 登入憑證", False, ("credentials", None, "登入憑證")),
    ("📀 任務 1：驗證作業系統映像檔", False, ("task", 1, "驗證作業系統映像檔")),
    ("步驟 2：開啟介面", False, ("task", 2, "開啟介面")),
    ("🏋️ 加碼練習：看透抽象層（選做，給對命令列好奇的您）", False,
     ("optional", None, "加碼練習：看透抽象層")),
    ("💼 為什麼這很重要？", False, ("why", None, "為什麼這很重要？")),
    ("📚 更多資訊", False, ("more", None, "更多資訊")),
    ("什麼是 Longhorn？", False, ("section", None, "什麼是 Longhorn？")),
    # ja
    ("第3章:フラッシュ・クラッシュ", True, ("cover", None, "フラッシュ・クラッシュ")),
    ("あなたのアーキテクト認証情報", False, ("credentials", None, "あなたのアーキテクト認証情報")),
    ("タスク1：物理ノードのトポロジーを確認する", False, ("task", 1, "物理ノードのトポロジーを確認する")),
    ("タスク5:通常運用の再開", False, ("task", 5, "通常運用の再開")),
    ("課題1: OSイメージを確認する", False, ("task", 1, "OSイメージを確認する")),
    ("ステップ2 画面を開く", False, ("task", 2, "画面を開く")),
    ("ボーナスドリル: 抽象化の裏側を見る(オプション、コマンドラインに興味がある方向け)", False,
     ("optional", None, "ボーナスドリル: 抽象化の裏側を見る")),
    ("ボーナスドリル：マイグレーションの記録証跡（コマンドラインが好きな方向け、任意）", False,
     ("optional", None, "ボーナスドリル：マイグレーションの記録証跡")),
    ("タスク2: VMを作成する(名前は任意)", False, ("task", 2, "VMを作成する(名前は任意)")),
    ("なぜこれが重要なのか?", False, ("why", None, "なぜこれが重要なのか?")),
    ("詳細情報", False, ("more", None, "詳細情報")),
    # it
    ("Capitolo 3: Il Flash Crash", True, ("cover", None, "Il Flash Crash")),
    ("Credenziali di accesso", False, ("credentials", None, "Credenziali di accesso")),
    ("Attività 2: Eseguire il provisioning del motore di calcolo", False,
     ("task", 2, "Eseguire il provisioning del motore di calcolo")),
    ("Compito 4: Pianifica i backup", False, ("task", 4, "Pianifica i backup")),
    ("Esercitazione bonus: convalida il fabric di storage distribuito (facoltativa)", False,
     ("optional", None, "Esercitazione bonus: convalida il fabric di storage distribuito")),
    ("Esercizi bonus: per i curiosi della riga di comando (opzionale)", False,
     ("optional", None, "Esercizi bonus: per i curiosi della riga di comando")),
    ("Perché è importante?", False, ("why", None, "Perché è importante?")),
    ("Ulteriori informazioni", False, ("more", None, "Ulteriori informazioni")),
    ("Maggiori informazioni", False, ("more", None, "Maggiori informazioni")),
    # pt-BR / pt-PT
    ("Capítulo 3: O Crash Relâmpago", True, ("cover", None, "O Crash Relâmpago")),
    ("Suas Credenciais de Arquiteto", False, ("credentials", None, "Suas Credenciais de Arquiteto")),
    ("Tarefa 1: Verifique a imagem do sistema operacional", False,
     ("task", 1, "Verifique a imagem do sistema operacional")),
    ("Passo 2: Abrir a interface", False, ("task", 2, "Abrir a interface")),
    ("Treinos Bônus: para os curiosos por linha de comando (opcional)", False,
     ("optional", None, "Treinos Bônus: para os curiosos por linha de comando")),
    ("Por que isso importa?", False, ("why", None, "Por que isso importa?")),
    ("Porque é que isto importa?", False, ("why", None, "Porque é que isto importa?")),
    ("Mais informações", False, ("more", None, "Mais informações")),
    # es
    ("Capítulo 3: El Flash Crash", True, ("cover", None, "El Flash Crash")),
    ("Credenciales de acceso", False, ("credentials", None, "Credenciales de acceso")),
    ("Tarea 1: Verificar la imagen", False, ("task", 1, "Verificar la imagen")),
    ("Ejercicios bonus: para curiosos (opcional)", False, ("optional", None, "Ejercicios bonus: para curiosos")),
    ("¿Por qué es importante?", False, ("why", None, "Por qué es importante?")),
    ("Más información", False, ("more", None, "Más información")),
    # English headings that look close but stay what they were
    ("The bonus round", False, ("section", None, "The bonus round")),
    ("Partner portal", False, ("section", None, "Partner portal")),
])
def test_classify_translated(title, first, want):
    assert classify(title, first=first) == want


ZH_CHAPTER = """⚡ 第三章：閃電崩盤
=============================

故事。

🔐 登入憑證
====================

使用者名稱：admin

📀 任務 1：驗證作業系統映像檔
============================================

驗證。

🚀 任務 2：佈建運算引擎
===========================================

建立。

🏋️ 加碼練習：看透抽象層（選做，給對命令列好奇的您）
========================================================================================

kubectl get vm

💼 為什麼這很重要？
========================

商業價值。

📚 更多資訊
===================

- 連結
"""


def test_outline_translated_chapter_has_the_english_shape():
    o = outline(ZH_CHAPTER)
    assert [s["kind"] for s in o["sections"]] == ["cover", "credentials", "task", "task", "optional", "why", "more"]
    assert [(s["kind"], s["number"], s["name"]) for s in o["steps"]] == [
        ("task", 1, "驗證作業系統映像檔"),
        ("task", 2, "佈建運算引擎"),
        ("optional", None, "加碼練習：看透抽象層"),
    ]


# Resolved at import: test fixtures may point HOME elsewhere while a test runs.
_TRACK = Path(os.environ.get("RODEO_PLAYER_TRACK", Path.home() / "GitHub" / "suse-virt-rodeo"))
REAL_TRACK = _TRACK if (_TRACK / "03-the-flash-crash-first-vm" / "assignment.md").is_file() else None


@pytest.mark.skipif(REAL_TRACK is None, reason="set RODEO_PLAYER_TRACK to a suse-virt-rodeo checkout")
def test_real_track_every_chapter_has_a_cover_and_steps():
    from rodeo.player.runner import load_track, render_body, strip_rmstory_spans

    for ch in load_track(REAL_TRACK):
        number, name = chapter_name(ch.title)
        assert number == ch.index + 1 and name
        o = outline(render_body(strip_rmstory_spans(ch.body), {}))
        assert o["sections"][0]["kind"] == "cover"
        assert o["steps"]
        if number < 8:  # chapter 8 is the wrap-up, with no tasks
            assert all(s["name"] for s in o["steps"])
            assert {"why", "more"} <= {s["kind"] for s in o["sections"]}
