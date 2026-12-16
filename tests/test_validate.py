import json
import os

from aliases import normalize
from validate import (
    check_bullet_rewrites,
    clean_result,
    clean_suggestions,
    compute_points_gain,
    compute_score,
    evidence_found,
    score_breakdown,
    score_reasons,
    _normalize_for_matching,
    _safe_float,
)

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures")


def skill(name, level="required", matched=True):
    return {"skill": name, "level": level, "matched": matched}


# ---------- compute_score ----------

def test_score_all_required_matched_no_years_no_role_fit():
    # 70 (all matched) + 20 (no years asked, so full marks) + 0 (role_fit 0)
    skills = [skill("Python"), skill("Docker")]
    assert compute_score(skills, None, None, 0) == 90


def test_score_years_required_zero_means_full_marks():
    # 0 is the schema's "the JD does not state a number" value, same as None
    skills = [skill("Python"), skill("Docker")]
    assert compute_score(skills, 0, 0, 0) == 90


def test_score_all_matched_full_years_and_role_fit():
    skills = [skill("Python"), skill("Docker")]
    assert compute_score(skills, 2, 5, 2) == 100


def test_score_none_matched_with_years_and_role_mismatch_too():
    # 0 (none matched) + 0 (years_shown 0 of 5 required) + 0 (role_fit 0) == worst case
    skills = [skill("Python", matched=False), skill("Docker", matched=False)]
    assert compute_score(skills, 5, 0, 0) == 0


def test_score_preferred_only_gap():
    # all required skills matched, only a preferred one missing: should stay near the top
    skills = [skill("Python"), skill("Docker"), skill("Kubernetes", level="preferred", matched=False)]
    score = compute_score(skills, None, None, 2)
    assert score >= 90


def test_score_years_mismatch_lowers_years_part():
    skills = [skill("Python"), skill("Docker")]
    full_years = compute_score(skills, 5, 5, 2)
    short_years = compute_score(skills, 5, 1, 2)
    assert short_years < full_years
    assert full_years == 100
    # r = 1/5 = 0.2, m = 0.5 + 0.5*0.2 = 0.6 -> round(0.6*(70+10) + 20*0.2) = round(52.0)
    assert short_years == 52


def test_score_invalid_input_is_zero_even_with_perfect_skills():
    skills = [skill("Python"), skill("Docker")]
    assert compute_score(skills, 2, 5, 2, is_valid=False) == 0


# ---------- score_breakdown ----------

def _recombine(breakdown):
    return round(
        breakdown["seniority_multiplier"] * (breakdown["skills_points"] + breakdown["role_fit_points"])
        + breakdown["experience_points"]
    )


def test_score_breakdown_matches_compute_score_components():
    skills = [skill("Python"), skill("Docker")]
    breakdown = score_breakdown(skills, 5, 1, 2)
    assert breakdown == {
        "skills_points": 70.0,
        "experience_points": 4.0,  # 20 * (1 / 5)
        "role_fit_points": 10.0,
        "seniority_multiplier": 0.6,  # 0.5 + 0.5 * (1 / 5)
        "years_required": 5,
        "years_shown": 1,
        "role_fit": 2,
        "detected_role": "generic",  # score_breakdown's own default when not passed in
    }
    assert compute_score(skills, 5, 1, 2) == _recombine(breakdown)


def test_score_breakdown_preferred_only_gap_matches_compute_score():
    skills = [skill("Python"), skill("Docker"), skill("Kubernetes", level="preferred", matched=False)]
    breakdown = score_breakdown(skills, None, None, 2)
    assert compute_score(skills, None, None, 2) == _recombine(breakdown)


def test_score_breakdown_invalid_input_zeroes_points_but_keeps_raw_values():
    skills = [skill("Python"), skill("Docker")]
    breakdown = score_breakdown(skills, 5, 5, 2, is_valid=False)
    assert breakdown["skills_points"] == 0.0
    assert breakdown["experience_points"] == 0.0
    assert breakdown["role_fit_points"] == 0.0
    assert breakdown["seniority_multiplier"] == 1.0  # years_shown 5 of 5 required -> r=1, informational only
    assert breakdown["years_required"] == 5
    assert breakdown["years_shown"] == 5
    assert breakdown["role_fit"] == 2
    assert compute_score(skills, 5, 5, 2, is_valid=False) == 0


# ---------- seniority multiplier ----------

def test_seniority_multiplier_full_years_gives_multiplier_one():
    skills = [skill("Python"), skill("Docker")]
    breakdown = score_breakdown(skills, 5, 5, 2)
    assert breakdown["seniority_multiplier"] == 1.0


def test_seniority_multiplier_zero_years_shown_gives_half():
    skills = [skill("Python"), skill("Docker")]
    breakdown = score_breakdown(skills, 5, 0, 2)
    assert breakdown["seniority_multiplier"] == 0.5


def test_seniority_multiplier_missing_years_required_gives_full_marks():
    skills = [skill("Python"), skill("Docker")]
    breakdown = score_breakdown(skills, None, None, 2)
    assert breakdown["seniority_multiplier"] == 1.0
    breakdown_zero = score_breakdown(skills, 0, 0, 2)
    assert breakdown_zero["seniority_multiplier"] == 1.0


def test_seniority_multiplier_scales_skills_and_role_fit_but_not_experience():
    skills = [skill("Python"), skill("Docker")]
    breakdown = score_breakdown(skills, 10, 2.5, 2)  # r = 0.25, m = 0.625, rounded to 2dp for display
    assert breakdown["seniority_multiplier"] == 0.62
    assert breakdown["skills_points"] == 70.0  # unscaled raw point, multiplier applies on top
    assert breakdown["role_fit_points"] == 10.0
    assert breakdown["experience_points"] == 5.0  # 20 * 0.25, not touched by the multiplier
    assert compute_score(skills, 10, 2.5, 2) == round(0.625 * (70 + 10) + 5.0)


def test_seniority_multiplier_negative_years_shown_clamps_ratio_to_zero():
    skills = [skill("Python"), skill("Docker")]
    breakdown = score_breakdown(skills, 5, -3, 2)
    assert breakdown["seniority_multiplier"] == 0.5  # same floor as years_shown == 0
    assert breakdown["experience_points"] == 0.0


# ---------- _safe_float ----------

def test_safe_float_rejects_nan_and_inf():
    assert _safe_float(float("nan")) is None
    assert _safe_float(float("inf")) is None
    assert _safe_float(float("-inf")) is None
    assert _safe_float(float("nan"), default=0) == 0


def test_safe_float_accepts_negative_numbers():
    assert _safe_float(-5) == -5.0
    assert _safe_float("-2.5") == -2.5


# ---------- decimal years ----------

def test_decimal_years_four_months_ratio():
    skills = [skill("Python"), skill("Docker")]
    breakdown = score_breakdown(skills, 1, 0.33, 2)
    assert breakdown["experience_points"] == round(20.0 * 0.33, 2)
    assert breakdown["years_required"] == 1
    assert breakdown["years_shown"] == 0.33


# ---------- role_fit is independent of seniority ----------

def test_role_fit_points_do_not_depend_on_years():
    skills = [skill("Python"), skill("Docker")]
    junior = score_breakdown(skills, 10, 0, 2)
    senior = score_breakdown(skills, 10, 10, 2)
    assert junior["role_fit_points"] == senior["role_fit_points"] == 10.0
    # only the multiplier (applied in compute_score, not role_fit_points itself) differs
    assert junior["seniority_multiplier"] != senior["seniority_multiplier"]


def test_score_no_skills_contributes_zero_skills_part():
    assert compute_score([], None, None, 2) == 20 + 10  # years full (none asked) + role fit


# ---------- evidence_found ----------
# resume_norm must be built with _normalize_for_matching (not the plain whitespace-only
# _normalize_text), since that is what check_required_skills now uses in production.

def test_evidence_found_present():
    resume_norm = _normalize_for_matching("Built REST APIs with FastAPI and PostgreSQL.")
    assert evidence_found("Built REST APIs with FastAPI", resume_norm)


def test_evidence_found_missing():
    resume_norm = _normalize_for_matching("Built REST APIs with FastAPI and PostgreSQL.")
    assert not evidence_found("Led a team of 10 engineers", resume_norm)


def test_evidence_found_different_spacing_and_case():
    resume_norm = _normalize_for_matching("Built   REST   APIs with   FastAPI.")
    assert evidence_found("built rest apis with fastapi", resume_norm)


def test_evidence_found_empty_or_non_string():
    resume_norm = _normalize_for_matching("Built REST APIs with FastAPI.")
    assert not evidence_found("", resume_norm)
    assert not evidence_found(None, resume_norm)


def test_evidence_found_whole_word_sql_does_not_match_inside_nosql():
    resume_norm = _normalize_for_matching("Experience with NoSQL databases like MongoDB.")
    assert not evidence_found("SQL", resume_norm)


def test_evidence_found_whole_word_sql_matches_as_its_own_word():
    resume_norm = _normalize_for_matching("Experience with SQL databases like PostgreSQL.")
    assert evidence_found("SQL", resume_norm)


def test_evidence_found_java_does_not_match_inside_javascript():
    resume_norm = _normalize_for_matching("Skilled in JavaScript and Node.js.")
    assert not evidence_found("Java", resume_norm)


def test_evidence_found_invented_evidence_still_fails():
    resume_norm = _normalize_for_matching("Built REST APIs with FastAPI and PostgreSQL.")
    assert not evidence_found("Expert in quantum teleportation", resume_norm)


def test_evidence_found_crosses_full_stop_newline_and_bullet():
    # The model's quote naturally drops list markup; the resume text that produced it
    # does not, so the two must normalize to the same thing for the match to succeed.
    resume = "Shipped the service.\n- Led a team of 5 engineers\n* Reduced latency by 40%"
    resume_norm = _normalize_for_matching(resume)
    assert evidence_found("Shipped the service. Led a team of 5 engineers", resume_norm)
    assert evidence_found("Led a team of 5 engineers Reduced latency by 40%", resume_norm)


def test_evidence_found_ml_strong_docker_bug():
    # The exact reported bug: evidence quoted across a sentence + bullet boundary in the
    # ml_strong fixture used to fail because the bullet "-" survived normalization.
    with open(os.path.join(FIXTURES_DIR, "ml_strong.json")) as f:
        resume = json.load(f)["resume"]
    resume_norm = _normalize_for_matching(resume)
    assert evidence_found("containerized with Docker. Used AWS SageMaker", resume_norm)


# ---------- evidence_found: skill names with symbols ----------

def test_evidence_found_symbol_skills_match_when_present():
    cases = [
        ("C++", "Experienced in C++ and Python."),
        ("C#", "Built services in C# and .NET."),
        (".NET", "Built services in C# and .NET."),
        ("Node.js", "Backend work with Node.js and Express."),
        ("CI/CD", "Set up CI/CD pipelines with GitHub Actions."),
        ("scikit-learn", "Used scikit-learn and Pandas for ML."),
    ]
    for skill, resume in cases:
        resume_norm = _normalize_for_matching(resume)
        assert evidence_found(skill, resume_norm), f"{skill!r} should match in {resume!r}"


def test_evidence_found_c_does_not_match_inside_cpp_or_cuda():
    assert not evidence_found("C", _normalize_for_matching("Experienced in C++ and Python."))
    assert not evidence_found("C", _normalize_for_matching("Experience with CUDA programming."))


def test_evidence_found_c_matches_as_its_own_word():
    assert evidence_found("C", _normalize_for_matching("Wrote drivers in C on embedded Linux."))


# ---------- alias normalization ----------

def test_alias_normalization_known_aliases():
    assert normalize("K8s") == "Kubernetes"
    assert normalize("js") == "JavaScript"
    assert normalize(" TS ") == "TypeScript"
    assert normalize("Postgres") == "PostgreSQL"
    assert normalize("ml") == "Machine Learning"


def test_alias_normalization_unknown_skill_is_kept_as_is():
    assert normalize("Rust") == "Rust"


# ---------- clean_result: malformed input must not crash ----------

def test_clean_result_none_raw():
    result = clean_result(None, "some resume text")
    assert result["score"] == 0
    assert result["matched_skills"] == []
    assert result["missing_skills"] == []
    assert result["suggestions"] == []


def test_clean_result_empty_dict():
    result = clean_result({}, "some resume text")
    assert result["score"] == 0


def test_clean_result_wrong_types_everywhere():
    raw = {
        "is_valid_resume_and_jd": "yes",  # not a bool
        "required_skills": "not a list",
        "years_required": "two",  # not an int
        "years_shown": [1, 2],
        "role_fit": "high",
        "suggestions": {"not": "a list"},
    }
    result = clean_result(raw, "resume text")
    # no usable skills (0) + no years asked once the bad value is dropped (20) + bad role_fit -> 0 (0)
    assert result["score"] == 20
    assert result["required_skills"] == []
    assert result["suggestions"] == []


def test_clean_result_garbage_items_inside_lists_are_skipped():
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            "not a dict",
            {"skill": 123, "level": "required", "matched": True, "evidence": "x"},
            {"skill": "Python", "level": "required", "matched": True, "evidence": "Python"},
        ],
        "years_required": None,
        "years_shown": None,
        "role_fit": 1,
        "suggestions": [
            {"text": "Mention a related project to show role fit", "target": "role"},
            {"text": 42, "target": "role"},  # text not a string, skipped
            123,  # not a dict/string, skipped
        ],
    }
    result = clean_result(raw, "I know Python well.")
    assert result["matched_skills"] == ["Python"]
    assert result["suggestions"] == ["Mention a related project to show role fit"]


def test_clean_result_matched_skill_without_real_evidence_is_demoted():
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            {"skill": "Kubernetes", "level": "required", "matched": True, "evidence": "never mentioned anywhere"},
        ],
        "years_required": None,
        "years_shown": None,
        "role_fit": 1,
        "suggestions": [],
    }
    result = clean_result(raw, "I know Python and Docker.")
    assert result["matched_skills"] == []
    assert result["missing_skills"] == ["Kubernetes"]
    # 0 (the one required skill is unmatched) + 20 (no years asked) + 5 (role_fit 1 of 2)
    assert result["score"] == 25


def test_clean_result_matched_true_with_bad_evidence_falls_back_to_skill_name():
    # evidence quote is wrong/not found, but the skill name itself is a whole word in
    # the resume, so it still counts as matched.
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            {"skill": "Docker", "level": "required", "matched": True, "evidence": "not a real quote"},
        ],
        "years_required": None,
        "years_shown": None,
        "role_fit": 1,
        "suggestions": [],
    }
    result = clean_result(raw, "I containerize services with Docker daily.")
    assert result["matched_skills"] == ["Docker"]
    assert result["required_skills"][0]["evidence"] == "Docker"


def test_clean_result_matched_false_never_falls_back_to_skill_name():
    # matched=false must never be rescued by the skill-name fallback, even if the skill
    # name is a whole word in the resume.
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            {"skill": "Docker", "level": "required", "matched": False, "evidence": ""},
        ],
        "years_required": None,
        "years_shown": None,
        "role_fit": 1,
        "suggestions": [],
    }
    result = clean_result(raw, "I containerize services with Docker daily.")
    assert result["matched_skills"] == []
    assert result["missing_skills"] == ["Docker"]


def test_clean_result_applies_aliases_in_output():
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            {"skill": "K8s", "level": "required", "matched": True, "evidence": "ran workloads on k8s"},
        ],
        "years_required": None,
        "years_shown": None,
        "role_fit": 2,
        "suggestions": [],
    }
    result = clean_result(raw, "Ran workloads on K8s in production.")
    assert result["matched_skills"] == ["Kubernetes"]


def test_clean_result_includes_score_breakdown():
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            {"skill": "Python", "level": "required", "matched": True, "evidence": "Python"},
        ],
        "years_required": 0,
        "years_shown": 0,
        "role_fit": 2,
        "suggestions": [],
    }
    result = clean_result(raw, "I know Python.", detected_role="backend")
    assert result["score"] == 100
    assert result["score_breakdown"] == {
        "skills_points": 70.0,
        "experience_points": 20.0,
        "role_fit_points": 10.0,
        "seniority_multiplier": 1.0,
        "years_required": 0,
        "years_shown": 0,
        "role_fit": 2,
        "detected_role": "backend",
    }
    # old fields are untouched by the new one
    assert result["matched_skills"] == ["Python"]


def test_clean_result_detected_role_defaults_to_generic():
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [],
        "years_required": 0,
        "years_shown": 0,
        "role_fit": 0,
        "suggestions": [],
    }
    result = clean_result(raw, "Nothing relevant.")
    assert result["score_breakdown"]["detected_role"] == "generic"


# ---------- score_reasons ----------

def test_score_reasons_empty_when_score_is_high():
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            {"skill": "Python", "level": "required", "matched": True, "evidence": "I know Python well"},
        ],
        "years_required": 0,
        "years_shown": 0,
        "role_fit": 2,
        "suggestions": [],
    }
    result = clean_result(raw, "I know Python well.")
    assert result["score"] >= 90
    assert result["score_reasons"] == []


def test_score_reasons_low_years_mentions_experience():
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            {"skill": "Python", "level": "required", "matched": True, "evidence": "I know Python well"},
        ],
        "years_required": 5,
        "years_shown": 1.5,
        "role_fit": 2,
        "suggestions": [],
    }
    result = clean_result(raw, "I know Python well.")
    assert result["score"] < 90
    assert any("Experience" in r and "5" in r and "1.5" in r for r in result["score_reasons"])


def test_score_reasons_missing_required_skills_are_named():
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            {"skill": "Python", "level": "required", "matched": True, "evidence": "I know Python well"},
            {"skill": "Docker", "level": "required", "matched": False, "evidence": ""},
            {"skill": "Kubernetes", "level": "required", "matched": False, "evidence": ""},
        ],
        "years_required": 0,
        "years_shown": 0,
        "role_fit": 2,
        "suggestions": [],
    }
    result = clean_result(raw, "I know Python well.")
    assert result["score"] < 90
    missing_reason = next(r for r in result["score_reasons"] if r.startswith("Missing required skills"))
    assert "Docker" in missing_reason
    assert "Kubernetes" in missing_reason


def test_score_reasons_missing_skill_names_joined_with_semicolon_and_truncated():
    # a skill name can itself contain commas (e.g. alternatives), so "; " is used to
    # join the list instead of ", "; only the first 3 names are shown, plus a count.
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            {"skill": "FastAPI, Flask, or Django", "level": "required", "matched": False, "evidence": ""},
            {"skill": "Docker", "level": "required", "matched": False, "evidence": ""},
            {"skill": "Kubernetes", "level": "required", "matched": False, "evidence": ""},
            {"skill": "PostgreSQL", "level": "required", "matched": False, "evidence": ""},
        ],
        "years_required": 0,
        "years_shown": 0,
        "role_fit": 2,
        "suggestions": [],
    }
    result = clean_result(raw, "Nothing relevant here.")
    missing_reason = next(r for r in result["score_reasons"] if r.startswith("Missing required skills"))
    assert missing_reason == (
        "Missing required skills: FastAPI, Flask, or Django; Docker; Kubernetes (+1 more)"
    )


def test_score_reasons_at_most_three():
    raw = {
        "is_valid_resume_and_jd": True,
        "required_skills": [
            {"skill": "Docker", "level": "required", "matched": False, "evidence": ""},
        ],
        "years_required": 5,
        "years_shown": 0,
        "role_fit": 0,
        "suggestions": [],
    }
    result = clean_result(raw, "Nothing relevant here.")
    assert len(result["score_reasons"]) <= 3


def test_score_reasons_empty_when_not_valid():
    raw = {
        "is_valid_resume_and_jd": False,
        "required_skills": [
            {"skill": "Docker", "level": "required", "matched": False, "evidence": ""},
        ],
        "years_required": 5,
        "years_shown": 0,
        "role_fit": 0,
        "suggestions": ["This is not a resume or job description."],
    }
    result = clean_result(raw, "A recipe for banana bread.")
    assert result["score"] == 0
    assert result["score_reasons"] == []


# ---------- check_bullet_rewrites ----------

_BULLET_RESUME = (
    "Built REST APIs with FastAPI.\n"
    "- Containerized the service with Docker\n"
    "- Reduced latency by 40% using caching"
)


def test_bullet_rewrite_original_found_in_resume_passes():
    rewrites = [{
        "original": "Containerized the service with Docker",
        "rewrite": "Containerized the backend service with Docker",
        "skill": "Docker",
    }]
    assert len(check_bullet_rewrites(rewrites, _BULLET_RESUME)) == 1


def test_bullet_rewrite_original_not_in_resume_fails():
    rewrites = [{
        "original": "Deployed the service to Kubernetes clusters",
        "rewrite": "Deployed to K8s",
        "skill": "Kubernetes",
    }]
    assert check_bullet_rewrites(rewrites, _BULLET_RESUME) == []


def test_bullet_rewrite_numbers_subset_of_original_passes():
    rewrites = [{
        "original": "Reduced latency by 40% using caching",
        "rewrite": "Reduced latency by 40 percent using a caching layer",
        "skill": "Caching",
    }]
    assert len(check_bullet_rewrites(rewrites, _BULLET_RESUME)) == 1


def test_bullet_rewrite_invented_number_fails():
    rewrites = [{
        "original": "Reduced latency by 40% using caching",
        "rewrite": "Reduced latency by 90% using caching",
        "skill": "Caching",
    }]
    assert check_bullet_rewrites(rewrites, _BULLET_RESUME) == []


def test_bullet_rewrite_known_skill_present_in_original_passes():
    rewrites = [{
        "original": "Containerized the service with Docker",
        "rewrite": "Used Docker to containerize the service",
        "skill": "Docker",
    }]
    assert len(check_bullet_rewrites(rewrites, _BULLET_RESUME)) == 1


def test_bullet_rewrite_introduces_new_tool_fails():
    rewrites = [{
        "original": "Containerized the service with Docker",
        "rewrite": "Containerized the service with Docker and deployed via Kubernetes",
        "skill": "Docker",
    }]
    assert check_bullet_rewrites(rewrites, _BULLET_RESUME) == []


def test_bullet_rewrite_not_identical_and_not_empty_passes():
    rewrites = [{
        "original": "Built REST APIs with FastAPI.",
        "rewrite": "Built REST APIs using the FastAPI framework.",
        "skill": "FastAPI",
    }]
    assert len(check_bullet_rewrites(rewrites, _BULLET_RESUME)) == 1


def test_bullet_rewrite_identical_to_original_fails():
    rewrites = [{
        "original": "Built REST APIs with FastAPI.",
        "rewrite": "Built REST APIs with FastAPI.",
        "skill": "FastAPI",
    }]
    assert check_bullet_rewrites(rewrites, _BULLET_RESUME) == []


def test_bullet_rewrite_empty_rewrite_fails():
    rewrites = [{"original": "Built REST APIs with FastAPI.", "rewrite": "", "skill": "FastAPI"}]
    assert check_bullet_rewrites(rewrites, _BULLET_RESUME) == []


def test_bullet_rewrites_capped_at_three():
    rewrites = [
        {"original": "Built REST APIs with FastAPI.", "rewrite": "Built REST APIs using FastAPI.", "skill": "FastAPI"},
        {"original": "Containerized the service with Docker", "rewrite": "Containerized the service via Docker", "skill": "Docker"},
        {"original": "Reduced latency by 40% using caching", "rewrite": "Cut latency by 40% with caching", "skill": "Caching"},
        {"original": "Built REST APIs with FastAPI.", "rewrite": "Delivered REST APIs with FastAPI.", "skill": "FastAPI"},
    ]
    assert len(check_bullet_rewrites(rewrites, _BULLET_RESUME)) == 3


def test_bullet_rewrites_malformed_input_does_not_crash():
    assert check_bullet_rewrites(None, _BULLET_RESUME) == []
    assert check_bullet_rewrites("not a list", _BULLET_RESUME) == []
    assert check_bullet_rewrites([123, "x", {}], _BULLET_RESUME) == []


# ---------- suggestions: points_gain and target validation ----------

def test_suggestions_empty_target_dropped():
    required_skills = [{"skill": "Docker", "level": "required", "matched": False}]
    breakdown = {"experience_points": 20.0, "seniority_multiplier": 1.0}
    raw = [{"text": "No target here", "target": ""}]
    assert clean_suggestions(raw, required_skills, breakdown, score=50) == []


def test_suggestions_unknown_skill_target_dropped():
    required_skills = [{"skill": "Docker", "level": "required", "matched": False}]
    breakdown = {"experience_points": 20.0, "seniority_multiplier": 1.0}
    raw = [{"text": "Learn Rust", "target": "Rust"}]
    assert clean_suggestions(raw, required_skills, breakdown, score=50) == []


def test_suggestions_duplicates_dropped():
    required_skills = [{"skill": "Docker", "level": "required", "matched": False}]
    breakdown = {"experience_points": 20.0, "seniority_multiplier": 1.0}
    raw = [
        {"text": "Add Docker evidence", "target": "Docker"},
        {"text": "Add Docker evidence", "target": "Docker"},
    ]
    result = clean_suggestions(raw, required_skills, breakdown, score=50)
    assert len(result) == 1


def test_suggestions_sorted_by_points_gain_descending():
    required_skills = [
        {"skill": "Docker", "level": "required", "matched": False},
        {"skill": "Kubernetes", "level": "preferred", "matched": False},
    ]
    breakdown = {
        "experience_points": 10.0, "seniority_multiplier": 1.0,
        "years_required": 5, "years_shown": 2,
        "role_fit_points": 5.0, "role_fit": 1,
        "skills_points": 40.0,
    }
    raw = [
        {"text": "Mention Kubernetes", "target": "Kubernetes"},
        {"text": "Add Docker evidence", "target": "Docker"},
    ]
    result = clean_suggestions(raw, required_skills, breakdown, score=50)
    gains = [s["points_gain"] for s in result]
    assert gains == sorted(gains, reverse=True)
    assert result[0]["target"] == "Docker"  # missing required: biggest gain here


def test_suggestions_missing_required_gain_higher_than_missing_preferred():
    required_skills = [
        {"skill": "Docker", "level": "required", "matched": False},
        {"skill": "Kubernetes", "level": "preferred", "matched": False},
    ]
    breakdown = {"experience_points": 20.0, "seniority_multiplier": 1.0}
    required_gain = compute_points_gain("Docker", required_skills, breakdown)
    preferred_gain = compute_points_gain("Kubernetes", required_skills, breakdown)
    assert required_gain > preferred_gain


def test_suggestions_format_target_dropped_for_valid_input():
    breakdown = {"seniority_multiplier": 1.0, "role_fit_points": 10.0, "role_fit": 2}
    assert compute_points_gain("format", [], breakdown) is None


def test_format_target_kept_for_invalid_input():
    raw = [{"text": "Fix the resume formatting", "target": "format"}]
    result = clean_suggestions(raw, required_skills=None, breakdown=None, score=0, is_valid=False)
    assert len(result) == 1
    assert result[0]["target"] == "format"


def test_suggestions_role_dropped_at_role_fit_2():
    breakdown = {"seniority_multiplier": 1.0, "role_fit_points": 10.0, "role_fit": 2}
    assert compute_points_gain("role", [], breakdown) is None


def test_suggestions_role_gain_bigger_at_role_fit_0_than_role_fit_1():
    breakdown_role_0 = {"seniority_multiplier": 1.0, "role_fit_points": 0.0, "role_fit": 0}
    breakdown_role_1 = {"seniority_multiplier": 1.0, "role_fit_points": 5.0, "role_fit": 1}
    gain_0 = compute_points_gain("role", [], breakdown_role_0)
    gain_1 = compute_points_gain("role", [], breakdown_role_1)
    assert gain_0 > gain_1 > 0


def test_suggestions_years_target_always_dropped():
    # score_reasons already covers the years gap, so "years" is never a valid target,
    # even when there is a real shortfall.
    breakdown = {"years_required": 10, "years_shown": 6, "experience_points": 12.0, "seniority_multiplier": 1.0}
    assert compute_points_gain("years", [], breakdown) is None


def test_suggestions_matched_skill_target_dropped():
    required_skills = [{"skill": "Python", "level": "required", "matched": True}]
    breakdown = {"seniority_multiplier": 1.0}
    assert compute_points_gain("Python", required_skills, breakdown) is None


def test_suggestions_high_score_keeps_only_real_gain():
    # role_fit is 1 (not 2), so there is still a real gain to close - this must survive
    # even once the score is already high.
    required_skills = [{"skill": "Docker", "level": "required", "matched": True}]
    breakdown = {
        "experience_points": 20.0, "seniority_multiplier": 1.0,
        "role_fit_points": 5.0, "role_fit": 1,
        "years_required": None, "years_shown": None,
    }
    raw = [{"text": "Show a project in the same domain", "target": "role"}]
    result = clean_suggestions(raw, required_skills, breakdown, score=95)
    assert len(result) == 1
    assert result[0]["points_gain"] > 0


def test_suggestions_invalid_input_keeps_simple_behaviour():
    raw = ["a plain string suggestion", {"text": "dup", "target": "Docker"}, {"text": "dup", "target": "Docker"}]
    result = clean_suggestions(raw, required_skills=None, breakdown=None, score=0, is_valid=False)
    texts = [s["text"] for s in result]
    assert "a plain string suggestion" in texts
    assert texts.count("dup") == 1  # still deduped
