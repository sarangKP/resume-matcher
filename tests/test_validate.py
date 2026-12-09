from aliases import normalize
from validate import clean_result, compute_score, evidence_found, score_breakdown, _normalize_text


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
    assert short_years == round(70 + 20 * (1 / 5) + 10)


def test_score_invalid_input_is_zero_even_with_perfect_skills():
    skills = [skill("Python"), skill("Docker")]
    assert compute_score(skills, 2, 5, 2, is_valid=False) == 0


# ---------- score_breakdown ----------

def test_score_breakdown_matches_compute_score_components():
    skills = [skill("Python"), skill("Docker")]
    breakdown = score_breakdown(skills, 5, 1, 2)
    assert breakdown == {
        "skills_points": 70.0,
        "experience_points": 4.0,  # 20 * (1 / 5)
        "role_fit_points": 10.0,
        "years_required": 5,
        "years_shown": 1,
        "role_fit": 2,
    }
    total = compute_score(skills, 5, 1, 2)
    assert total == round(
        breakdown["skills_points"] + breakdown["experience_points"] + breakdown["role_fit_points"]
    )


def test_score_breakdown_preferred_only_gap_matches_compute_score():
    skills = [skill("Python"), skill("Docker"), skill("Kubernetes", level="preferred", matched=False)]
    breakdown = score_breakdown(skills, None, None, 2)
    total = compute_score(skills, None, None, 2)
    assert total == round(
        breakdown["skills_points"] + breakdown["experience_points"] + breakdown["role_fit_points"]
    )


def test_score_breakdown_invalid_input_zeroes_points_but_keeps_raw_values():
    skills = [skill("Python"), skill("Docker")]
    breakdown = score_breakdown(skills, 5, 5, 2, is_valid=False)
    assert breakdown["skills_points"] == 0.0
    assert breakdown["experience_points"] == 0.0
    assert breakdown["role_fit_points"] == 0.0
    assert breakdown["years_required"] == 5
    assert breakdown["years_shown"] == 5
    assert breakdown["role_fit"] == 2
    assert compute_score(skills, 5, 5, 2, is_valid=False) == 0


def test_score_no_skills_contributes_zero_skills_part():
    assert compute_score([], None, None, 2) == 20 + 10  # years full (none asked) + role fit


# ---------- evidence_found ----------

def test_evidence_found_present():
    resume_norm = _normalize_text("Built REST APIs with FastAPI and PostgreSQL.")
    assert evidence_found("Built REST APIs with FastAPI", resume_norm)


def test_evidence_found_missing():
    resume_norm = _normalize_text("Built REST APIs with FastAPI and PostgreSQL.")
    assert not evidence_found("Led a team of 10 engineers", resume_norm)


def test_evidence_found_different_spacing_and_case():
    resume_norm = _normalize_text("Built   REST   APIs with   FastAPI.")
    assert evidence_found("built rest apis with fastapi", resume_norm)


def test_evidence_found_empty_or_non_string():
    resume_norm = _normalize_text("Built REST APIs with FastAPI.")
    assert not evidence_found("", resume_norm)
    assert not evidence_found(None, resume_norm)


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
        "role_fit": 2,
        "suggestions": [
            "a plain string suggestion",
            {"text": "a high impact one", "impact": "high"},
            {"text": 42, "impact": "high"},  # text not a string, skipped
            123,  # not a dict/string, skipped
        ],
    }
    result = clean_result(raw, "I know Python well.")
    assert result["matched_skills"] == ["Python"]
    assert "a high impact one" in result["suggestions"]
    assert "a plain string suggestion" in result["suggestions"]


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
    result = clean_result(raw, "I know Python.")
    assert result["score"] == 100
    assert result["score_breakdown"] == {
        "skills_points": 70.0,
        "experience_points": 20.0,
        "role_fit_points": 10.0,
        "years_required": 0,
        "years_shown": 0,
        "role_fit": 2,
    }
    # old fields are untouched by the new one
    assert result["matched_skills"] == ["Python"]
