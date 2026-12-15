import json
import os

from prompt import build_system_prompt, SYSTEM_PROMPT
from roles import detect_role

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures")


def _jd(fixture_name):
    with open(os.path.join(FIXTURES_DIR, f"{fixture_name}.json")) as f:
        return json.load(f)["jd"]


def test_ml_strong_detects_ml_ai():
    assert detect_role(_jd("ml_strong")) == "ml_ai"


def test_data_strong_detects_data_engineering():
    assert detect_role(_jd("data_strong")) == "data_engineering"


def test_backend_strong_detects_backend():
    assert detect_role(_jd("backend_strong")) == "backend"


def test_weak_match_and_not_a_resume_detect_backend_not_generic():
    # weak_match.json and not_a_resume.json reuse the exact same JD text as
    # backend_strong.json (they test a mismatched *resume* against a clear JD, not an
    # ambiguous JD). detect_role only reads the JD, so it correctly detects "backend"
    # here too - it cannot and should not know the resume is weak/not a resume at all.
    assert detect_role(_jd("weak_match")) == "backend"
    assert detect_role(_jd("not_a_resume")) == "backend"


def test_mixed_jd_gives_generic():
    # Deliberately half ML, half backend keywords, so no role is a clear (1.5x) winner.
    mixed_jd = (
        "Full Stack / ML Backend Engineer\n"
        "Build a FastAPI backend service with PostgreSQL and a REST API, and also train "
        "PyTorch models for computer vision, using scikit-learn and SageMaker for model "
        "deployment."
    )
    assert detect_role(mixed_jd) == "generic"


def test_empty_jd_gives_generic():
    assert detect_role("") == "generic"
    assert detect_role("   \n\t  ") == "generic"
    assert detect_role(None) == "generic"


def test_role_file_is_loaded_for_detected_role():
    p = build_system_prompt("backend")
    assert p.startswith(SYSTEM_PROMPT)
    assert "backend engineering role" in p
    assert len(p) > len(SYSTEM_PROMPT)


def test_role_file_is_absent_for_generic():
    assert build_system_prompt("generic") == SYSTEM_PROMPT


def test_role_file_is_absent_for_unknown_role_name():
    assert build_system_prompt("not_a_real_role") == SYSTEM_PROMPT
