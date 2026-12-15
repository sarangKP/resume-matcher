import math
import re

from aliases import normalize as normalize_skill

IMPACT_RANK = {"high": 0, "medium": 1, "low": 2}
LEVEL_WEIGHT = {"required": 1.0, "preferred": 0.2}


def _normalize_text(s):
    return " ".join(str(s).lower().split())


# \b treats + and # as separators, which makes "C" a "whole word" right up to the "+"
# in "C++" (so a bare "C" wrongly matches inside it). Adding them to the token class
# fixes that, while leaving . / - alone: CI/CD and scikit-learn already match fine
# since they start/end on a plain letter, and treating "." as a token char would break
# the far more common case of a quote sitting right before a sentence-ending period
# (e.g. "...knows Python." with no space before the period).
_TOKEN_CHAR = r"[A-Za-z0-9+#]"
_NOT_TOKEN_CHAR_RUN = re.compile(r"[^A-Za-z0-9+#]+")


def _normalize_for_matching(s):
    """Lowercase, then collapse every run of non-token characters - periods, bullets,
    dashes, newlines, double spaces, anything that is not [A-Za-z0-9+#] - into a single
    space. The model's quoted evidence naturally drops list-markup like a bullet "- ",
    so a resume line such as "Docker.\\n- Used AWS" must normalize the same way as the
    evidence "Docker. Used AWS" or an otherwise-correct quote fails to match."""
    return _NOT_TOKEN_CHAR_RUN.sub(" ", str(s).lower()).strip()


def evidence_found(evidence, resume_norm):
    """resume_norm must already be normalized with _normalize_for_matching. Whole-word
    match, so a quote like "SQL" does not match inside "NoSQL", and "C" does not match
    inside "C++" or "CUDA", while "C++", "C#", ".NET" etc. still match themselves."""
    if not isinstance(evidence, str) or not evidence.strip():
        return False
    quote = _normalize_for_matching(evidence)
    if not quote:
        return False
    pattern = rf"(?<!{_TOKEN_CHAR}){re.escape(quote)}(?!{_TOKEN_CHAR})"
    return re.search(pattern, resume_norm) is not None


def _safe_int(value, default=None):
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value, default=None):
    if value is None:
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default


def _seniority_ratio_and_multiplier(years_required, years_shown):
    """r = how much of the required years the resume shows (clamped to 0-1, full marks
    if the JD does not ask for a number). m scales skills/role_fit points by 0.5-1.0 so
    a junior resume against a senior JD cannot get full skills/role_fit credit."""
    if years_required is None or years_required <= 0:
        r = 1.0
    else:
        r = (years_shown or 0) / years_required
    r = max(0.0, min(r, 1.0))
    return r, 0.5 + 0.5 * r


def _score_parts(required_skills, years_required, years_shown, role_fit):
    """The three point contributions (skills out of 70, experience out of 20, role_fit
    out of 10), unrounded, plus the clamped role_fit and seniority multiplier used to
    compute the final score. Shared by compute_score and score_breakdown so they can
    never disagree."""
    total_weight = 0.0
    matched_weight = 0.0
    for item in required_skills:
        weight = LEVEL_WEIGHT.get(item.get("level"), LEVEL_WEIGHT["required"])
        total_weight += weight
        if item.get("matched"):
            matched_weight += weight
    skills_points = 70.0 * (matched_weight / total_weight) if total_weight > 0 else 0.0

    ratio, seniority_multiplier = _seniority_ratio_and_multiplier(years_required, years_shown)
    experience_points = 20.0 * ratio

    role_fit_clamped = max(0, min(2, _safe_int(role_fit, default=0)))
    role_fit_points = 10.0 * (role_fit_clamped / 2.0)

    return skills_points, experience_points, role_fit_points, role_fit_clamped, seniority_multiplier


def compute_score(required_skills, years_required, years_shown, role_fit, is_valid=True):
    if not is_valid:
        return 0

    skills_points, experience_points, role_fit_points, _, seniority_multiplier = _score_parts(
        required_skills, years_required, years_shown, role_fit
    )
    score = round(seniority_multiplier * (skills_points + role_fit_points) + experience_points)
    return max(0, min(100, score))


def score_breakdown(required_skills, years_required, years_shown, role_fit, is_valid=True, detected_role="generic"):
    """The exact numbers compute_score used, before rounding the total. detected_role is
    informational only (which role file, if any, went into the prompt) - it never changes
    the formula."""
    if is_valid:
        skills_points, experience_points, role_fit_points, role_fit_clamped, seniority_multiplier = _score_parts(
            required_skills, years_required, years_shown, role_fit
        )
    else:
        skills_points = experience_points = role_fit_points = 0.0
        role_fit_clamped = max(0, min(2, _safe_int(role_fit, default=0)))
        _, seniority_multiplier = _seniority_ratio_and_multiplier(years_required, years_shown)

    return {
        "skills_points": round(skills_points, 2),
        "experience_points": round(experience_points, 2),
        "role_fit_points": round(role_fit_points, 2),
        "seniority_multiplier": round(seniority_multiplier, 2),
        "years_required": years_required,
        "years_shown": years_shown,
        "role_fit": role_fit_clamped,
        "detected_role": detected_role,
    }


def _format_years(value):
    value = round(value, 2)
    return str(int(value)) if value == int(value) else str(value)


def score_reasons(required_skills, breakdown, score, is_valid=True):
    """Up to 3 short strings explaining the biggest point losses, built only from
    already-parsed values (no LLM call). Empty once the score is already high, or
    when the input was not a valid resume/JD pair in the first place."""
    if not is_valid or score >= 90:
        return []

    candidates = []

    skills_loss = 70.0 - breakdown["skills_points"]
    missing_required = [s["skill"] for s in required_skills if not s["matched"] and s["level"] == "required"]
    if skills_loss > 0 and missing_required:
        # "; " instead of ", " since a skill name can itself read like "FastAPI, Flask, or Django"
        names = "; ".join(missing_required[:3])
        if len(missing_required) > 3:
            names += f" (+{len(missing_required) - 3} more)"
        candidates.append((skills_loss, f"Missing required skills: {names}"))

    if breakdown["seniority_multiplier"] < 1.0 and breakdown["years_required"]:
        years_required = breakdown["years_required"]
        years_shown = breakdown["years_shown"] or 0
        candidates.append((
            20.0 - breakdown["experience_points"],
            f"Experience: JD needs {_format_years(years_required)} years, "
            f"resume shows {_format_years(years_shown)} years",
        ))

    role_fit_loss = 10.0 - breakdown["role_fit_points"]
    if role_fit_loss > 0:
        label = "different kind of role" if breakdown["role_fit"] == 0 else "partial match"
        candidates.append((role_fit_loss, f"Role fit: {label}"))

    candidates.sort(key=lambda c: c[0], reverse=True)
    return [text for _, text in candidates[:3]]


def check_required_skills(required_skills_raw, resume_text):
    """Normalizes the LLM's required_skills list and re-checks 'matched' against the resume
    text, since the evidence quote (not the model's own flag) is the source of truth."""
    if not isinstance(required_skills_raw, list):
        required_skills_raw = []

    resume_norm = _normalize_for_matching(resume_text or "")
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


def clean_result(raw, resume_text="", detected_role="generic"):
    if not isinstance(raw, dict):
        raw = {}

    is_valid = bool(raw.get("is_valid_resume_and_jd"))
    required_skills = check_required_skills(raw.get("required_skills"), resume_text)
    years_required = _safe_float(raw.get("years_required"))
    years_shown = _safe_float(raw.get("years_shown"))
    role_fit = _safe_int(raw.get("role_fit"), default=0)

    score = compute_score(required_skills, years_required, years_shown, role_fit, is_valid)
    breakdown = score_breakdown(required_skills, years_required, years_shown, role_fit, is_valid, detected_role)
    reasons = score_reasons(required_skills, breakdown, score, is_valid)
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
        "score_reasons": reasons,
    }
