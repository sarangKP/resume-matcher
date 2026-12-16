import importlib
import json

import prompt
import store
import validate


def test_hash_dir_changes_when_a_file_changes(tmp_path):
    (tmp_path / "rubric.md").write_text("rule one\nrule two\n")
    v1 = prompt._hash_dir(str(tmp_path))

    (tmp_path / "rubric.md").write_text("rule one\nrule two (edited)\n")
    v2 = prompt._hash_dir(str(tmp_path))

    assert v1 != v2


def test_hash_dir_same_for_unchanged_files(tmp_path):
    (tmp_path / "rubric.md").write_text("rule one\nrule two\n")
    v1 = prompt._hash_dir(str(tmp_path))
    v2 = prompt._hash_dir(str(tmp_path))

    assert v1 == v2


def test_skill_version_changes_when_schema_changes(tmp_path):
    (tmp_path / "rubric.md").write_text("same content\n")
    v1 = prompt._skill_version(str(tmp_path), {"a": 1})
    v2 = prompt._skill_version(str(tmp_path), {"a": 2})

    assert v1 != v2


def test_skill_version_same_regardless_of_schema_key_order(tmp_path):
    (tmp_path / "rubric.md").write_text("same content\n")
    v1 = prompt._skill_version(str(tmp_path), {"a": 1, "b": 2})
    v2 = prompt._skill_version(str(tmp_path), {"b": 2, "a": 1})

    assert v1 == v2


def test_hash_dir_changes_when_a_role_file_changes(tmp_path):
    # src/skill/roles/*.md sits one level under the hashed dir, same shape as production.
    roles_dir = tmp_path / "roles"
    roles_dir.mkdir()
    (roles_dir / "backend.md").write_text("backend role content\n")
    v1 = prompt._hash_dir(str(tmp_path))

    (roles_dir / "backend.md").write_text("backend role content, edited\n")
    v2 = prompt._hash_dir(str(tmp_path))

    assert v1 != v2


def test_make_hash_differs_for_different_skill_version(monkeypatch):
    monkeypatch.setattr(store, "SKILL_VERSION", "aaaaaaaa")
    h1 = store.make_hash("same resume", "same jd", "backend")

    monkeypatch.setattr(store, "SKILL_VERSION", "bbbbbbbb")
    h2 = store.make_hash("same resume", "same jd", "backend")

    assert h1 != h2


def test_make_hash_differs_for_different_detected_role():
    # Same SKILL_VERSION, same text - only the detected role differs. This is what makes
    # the cache key reflect a detection-code change even though src/roles.py itself is
    # not under src/skill/ and so is not covered by SKILL_VERSION's file hash.
    h1 = store.make_hash("same resume", "same jd", "backend")
    h2 = store.make_hash("same resume", "same jd", "ml_ai")

    assert h1 != h2


def test_bullet_rewrites_switch_off_by_default_and_absent_from_prompt_and_schema():
    assert validate.BULLET_REWRITES_ENABLED is False
    assert "bullet_rewrite" not in prompt.SYSTEM_PROMPT
    assert "bullet_rewrite" not in json.dumps(prompt.RESPONSE_SCHEMA)


def test_skill_version_changes_when_bullet_rewrites_switch_toggles(monkeypatch):
    v_off = prompt.SKILL_VERSION

    monkeypatch.setattr(validate, "BULLET_REWRITES_ENABLED", True)
    importlib.reload(prompt)
    try:
        v_on = prompt.SKILL_VERSION
        assert v_on != v_off
        assert "bullet_rewrite" in prompt.SYSTEM_PROMPT
        assert "bullet_rewrite" in json.dumps(prompt.RESPONSE_SCHEMA)
    finally:
        # restore the real (switch-off) module state for every test that runs after this one
        monkeypatch.undo()
        importlib.reload(prompt)
