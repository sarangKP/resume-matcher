import prompt
import store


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
