from aliases import normalize as normalize_skill

IMPACT_RANK = {"high": 0, "medium": 1, "low": 2}
LEVEL_WEIGHT = {"required": 1.0, "preferred": 0.2}


def _normalize_text(s):
    return " ".join(str(s).lower().split())


def evidence_found(evidence, resume_norm):
    """resume_norm must already be normalized with _normalize_text."""
    if not isinstance(evidence, str) or not evidence.strip():
        return False
    return _normalize_text(evidence) in resume_norm


def _safe_int(value, default=None):
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _score_parts(required_skills, years_required, years_shown, role_fit):
    """The three 0-70/0-20/0-10 point contributions, unrounded, plus the clamped
    role_fit used to compute them. Shared by compute_score and score_breakdown so
    they can never disagree."""
    total_weight = 0.0
    matched_weight = 0.0
    for item in required_skills:
        weight = LEVEL_WEIGHT.get(item.get("level"), LEVEL_WEIGHT["required"])
        total_weight += weight
        if item.get("matched"):
            matched_weight += weight
    skills_points = 70.0 * (matched_weight / total_weight) if total_weight > 0 else 0.0

    if years_required is None or years_required <= 0:
        experience_points = 20.0
    else:
        experience_points = 20.0 * min((years_shown or 0) / years_required, 1.0)

    role_fit_clamped = max(0, min(2, _safe_int(role_fit, default=0)))
    role_fit_points = 10.0 * (role_fit_clamped / 2.0)

    return skills_points, experience_points, role_fit_points, role_fit_clamped


def compute_score(required_skills, years_required, years_shown, role_fit, is_valid=True):
    if not is_valid:
        return 0

    skills_points, experience_points, role_fit_points, _ = _score_parts(
        required_skills, years_required, years_shown, role_fit
    )
    score = round(skills_points + experience_points + role_fit_points)
    return max(0, min(100, score))


def score_breakdown(required_skills, years_required, years_shown, role_fit, is_valid=True):
    """The exact numbers compute_score used, before rounding the total."""
    if is_valid:
        skills_points, experience_points, role_fit_points, role_fit_clamped = _score_parts(
            required_skills, years_required, years_shown, role_fit
        )
    else:
        skills_points = experience_points = role_fit_points = 0.0
        role_fit_clamped = max(0, min(2, _safe_int(role_fit, default=0)))

    return {
        "skills_points": round(skills_points, 2),
        "experience_points": round(experience_points, 2),
        "role_fit_points": round(role_fit_points, 2),
        "years_required": years_required,
        "years_shown": years_shown,
        "role_fit": role_fit_clamped,
    }


def check_required_skills(required_skills_raw, resume_text):
    """Normalizes the LLM's required_skills list and re-checks 'matched' against the resume
    text, since the evidence quote (not the model's own flag) is the source of truth."""
    if not isinstance(required_skills_raw, list):
        required_skills_raw = []

    resume_norm = _normalize_text(resume_text or "")
    checked = []
    for item in required_skills_raw:
        if not isinstance(item, dict):
            continue
        skill = item.get("skill")
        if not isinstance(skill, str) or not skill.strip():
            continue
        level = item.get("level") if item.get("level") in LEVEL_WEIGHT else "required"
        evidence = item.get("evidence") if isinstance(item.get("evidence"), str) else ""
        matched = bool(item.get("matched")) and evidence_found(evidence, resume_norm)
        checked.append({
            "skill": normalize_skill(skill)[:60],
            "level": level,
            "matched": matched,
            "evidence": evidence.strip()[:200] if matched else "",
        })
        if len(checked) == 30:
            break
    return checked


def _matched_and_missing(checked_skills):
    matched = {}
    missing = {}
    for item in checked_skills:
        key = item["skill"].lower()
        if item["matched"]:
            matched[key] = item["skill"]
            missing.pop(key, None)
        elif key not in matched:
            missing[key] = item["skill"]
    return sorted(matched.values(), key=str.lower)[:30], sorted(missing.values(), key=str.lower)[:30]


def clean_suggestions(suggestions_raw):
    items = []
    for item in suggestions_raw if isinstance(suggestions_raw, list) else []:
        if isinstance(item, dict):
            text, impact = item.get("text"), item.get("impact")
        elif isinstance(item, str):
            text, impact = item, "medium"
        else:
            continue
        if not isinstance(text, str) or not text.strip():
            continue
        impact = impact if impact in IMPACT_RANK else "medium"
        items.append({"text": text.strip()[:300], "impact": impact})
        if len(items) == 30:  # cap before sort/slice so one huge list can't blow up the sort
            break

    items.sort(key=lambda s: IMPACT_RANK[s["impact"]])
    return items[:5]


def clean_result(raw, resume_text=""):
    if not isinstance(raw, dict):
        raw = {}

    is_valid = bool(raw.get("is_valid_resume_and_jd"))
    required_skills = check_required_skills(raw.get("required_skills"), resume_text)
    years_required = _safe_int(raw.get("years_required"))
    years_shown = _safe_int(raw.get("years_shown"))
    role_fit = _safe_int(raw.get("role_fit"), default=0)

    score = compute_score(required_skills, years_required, years_shown, role_fit, is_valid)
    breakdown = score_breakdown(required_skills, years_required, years_shown, role_fit, is_valid)
    matched_skills, missing_skills = _matched_and_missing(required_skills)
    suggestions = clean_suggestions(raw.get("suggestions"))

    return {
        "score": score,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "suggestions": [s["text"] for s in suggestions],
        "required_skills": required_skills,
        "suggestions_detail": suggestions,
        "score_breakdown": breakdown,
    }
