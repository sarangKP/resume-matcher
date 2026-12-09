import glob
import hashlib
import os

_SKILL_DIR = os.path.join(os.path.dirname(__file__), "skill")


def _hash_dir(path):
    """Short hash over the relative path and content of every file under path."""
    file_paths = sorted(
        p for p in glob.glob(os.path.join(path, "**", "*"), recursive=True) if os.path.isfile(p)
    )
    h = hashlib.sha256()
    for p in file_paths:
        h.update(os.path.relpath(p, path).encode("utf-8"))
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()[:8]


SKILL_VERSION = _hash_dir(_SKILL_DIR)

with open(os.path.join(_SKILL_DIR, "rubric.md"), encoding="utf-8") as f:
    _RUBRIC = f.read()

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {
            "type": "integer",
            "description": "Match score from 0 to 100",
        },
        "matched_skills": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Skills the JD asks for that the resume clearly shows",
        },
        "missing_skills": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Skills the JD asks for that the resume does not show",
        },
        "suggestions": {
            "type": "array",
            "items": {"type": "string"},
            "description": "3 to 5 short, practical suggestions",
        },
    },
    "required": ["score", "matched_skills", "missing_skills", "suggestions"],
}

SYSTEM_PROMPT = _RUBRIC


def build_user_prompt(resume, jd):
    return (
        "=== RESUME START ===\n"
        f"{resume}\n"
        "=== RESUME END ===\n\n"
        "=== JD START ===\n"
        f"{jd}\n"
        "=== JD END ==="
    )
