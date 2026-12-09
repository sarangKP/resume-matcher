import os

import prompt
import store

OLD_PROMPT_PATH = os.path.join(os.path.dirname(__file__), "old_system_prompt.txt")


def test_system_prompt_unchanged():
    with open(OLD_PROMPT_PATH, encoding="utf-8") as f:
        old = f.read()
    assert prompt.SYSTEM_PROMPT == old


def test_skill_version_changes_when_a_skill_file_changes(tmp_path):
    (tmp_path / "rubric.md").write_text("rule one\nrule two\n")
    v1 = prompt._hash_dir(str(tmp_path))

    (tmp_path / "rubric.md").write_text("rule one\nrule two (edited)\n")
    v2 = prompt._hash_dir(str(tmp_path))

    assert v1 != v2


def test_skill_version_same_for_unchanged_files(tmp_path):
    (tmp_path / "rubric.md").write_text("rule one\nrule two\n")
    v1 = prompt._hash_dir(str(tmp_path))
    v2 = prompt._hash_dir(str(tmp_path))

    assert v1 == v2


def test_make_hash_differs_for_different_skill_version(monkeypatch):
    monkeypatch.setattr(store, "SKILL_VERSION", "aaaaaaaa")
    h1 = store.make_hash("same resume", "same jd")

    monkeypatch.setattr(store, "SKILL_VERSION", "bbbbbbbb")
    h2 = store.make_hash("same resume", "same jd")

    assert h1 != h2
