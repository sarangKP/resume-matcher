import glob
import hashlib
import json
import os

from roles import ROLE_FILES
from validate import BULLET_REWRITES_ENABLED

_SKILL_DIR = os.path.join(os.path.dirname(__file__), "skill")
_ROLES_DIR = os.path.join(_SKILL_DIR, "roles")


def _hash_dir(path):
    """Short hash over the relative path and content of every file under path, in sorted order."""
    file_paths = sorted(
        p for p in glob.glob(os.path.join(path, "**", "*"), recursive=True) if os.path.isfile(p)
    )
    h = hashlib.sha256()
    for p in file_paths:
        h.update(os.path.relpath(p, path).encode("utf-8"))
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()[:8]


RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "is_valid_resume_and_jd": {
            "type": "boolean",
            "description": "False if the resume text is not a resume, or the JD text is not a job description",
        },
        "required_skills": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "skill": {
                        "type": "string",
                        "description": "Short skill name, for example Python, AWS Lambda, Docker",
                    },
                    "level": {"type": "string", "enum": ["required", "preferred"]},
                    "matched": {"type": "boolean"},
                    "evidence": {
                        "type": "string",
                        "description": (
                            "A 3 to 10 word phrase copied exactly from the resume text "
                            "(not just the skill name), empty if not matched"
                        ),
                    },
                },
                "required": ["skill", "level", "matched", "evidence"],
            },
        },
        "years_required": {
            "type": "number",
            "description": "Years of experience the JD asks for, decimals allowed (0.5 = 6 months), 0 if not stated",
        },
        "years_shown": {
            "type": "number",
            "description": "Years of relevant experience the resume shows, decimals allowed (0.33 = 4 months), 0 if unclear",
        },
        "role_fit": {
            "type": "integer",
            "description": (
                "0 = different kind of role/domain, 1 = related domain, 2 = same kind of role/domain. "
                "Based only on job type, never on seniority or years of experience."
            ),
        },
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "target": {
                        "type": "string",
                        "description": 'A skill name from required_skills that is not yet matched, or "years" or "role"',
                    },
                },
                "required": ["text", "target"],
            },
            "description": "Up to 5 suggestions that could raise the match score, each with a target",
        },
    },
    "required": [
        "is_valid_resume_and_jd",
        "required_skills",
        "years_required",
        "years_shown",
        "role_fit",
        "suggestions",
    ],
}

_BULLET_REWRITES_PROPERTY = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "original": {
                "type": "string",
                "description": "A full bullet copied exactly from the resume text",
            },
            "rewrite": {
                "type": "string",
                "description": "The same bullet reworded using the JD's wording for a skill it already shows",
            },
            "skill": {"type": "string", "description": "The skill name this rewrite highlights"},
        },
        "required": ["original", "rewrite", "skill"],
    },
    "description": "Up to 3 rewritten bullets, only rephrasing what the bullet already shows",
}

if BULLET_REWRITES_ENABLED:
    RESPONSE_SCHEMA["properties"]["bullet_rewrites"] = _BULLET_REWRITES_PROPERTY
    RESPONSE_SCHEMA["required"].append("bullet_rewrites")


def _skill_version(dir_path, schema):
    """Changes whenever a skill file's content/path changes, or the response schema changes."""
    h = hashlib.sha256()
    h.update(_hash_dir(dir_path).encode("utf-8"))
    h.update(json.dumps(schema, sort_keys=True).encode("utf-8"))
    return h.hexdigest()[:8]


SKILL_VERSION = _skill_version(_SKILL_DIR, RESPONSE_SCHEMA)

with open(os.path.join(_SKILL_DIR, "rubric.md"), encoding="utf-8") as f:
    SYSTEM_PROMPT = f.read()

if BULLET_REWRITES_ENABLED:
    with open(os.path.join(_SKILL_DIR, "bullet_rewrites.md"), encoding="utf-8") as f:
        SYSTEM_PROMPT += "\n" + f.read()


def build_system_prompt(detected_role):
    """Static rubric first, then the role file if one was detected - resume/JD are never
    part of this, they stay in the user message via build_user_prompt."""
    filename = ROLE_FILES.get(detected_role)
    if not filename:
        return SYSTEM_PROMPT
    with open(os.path.join(_ROLES_DIR, filename), encoding="utf-8") as f:
        role_text = f.read()
    return SYSTEM_PROMPT + "\n\n" + role_text


def build_user_prompt(resume, jd):
    return (
        "=== RESUME START ===\n"
        f"{resume}\n"
        "=== RESUME END ===\n\n"
        "=== JD START ===\n"
        f"{jd}\n"
        "=== JD END ==="
    )
