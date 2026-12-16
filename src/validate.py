import math
import re

from aliases import ALIASES, normalize as normalize_skill

LEVEL_WEIGHT = {"required": 1.0, "preferred": 0.2}
BULLET_REWRITES_ENABLED = False  # one switch: off means no bullet_rewrites in the schema/
                                  # rubric sent to the LLM, and clean_result always returns []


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


_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_ALIAS_TERMS = sorted({k.lower() for k in ALIASES} | {v.lower() for v in ALIASES.values()})


def _numbers_in(text):
    return set(_NUMBER_RE.findall(text))


def _alias_terms_in(text_norm):
    """text_norm must already be normalized with _normalize_for_matching."""
    return {t for t in _ALIAS_TERMS if evidence_found(t, text_norm)}


def check_bullet_rewrites(bullet_rewrites_raw, resume_text):
    """Keeps up to 3 rewrites, dropping (silently) any that is not a real rephrasing of
    a bullet that is actually in the resume: the original must be found in the resume
    (same normalization as evidence_found), every number in the rewrite must already be
    in the original, and any skill/alias from src/aliases.py in the rewrite must already
    be in the original. A rewrite that is empty or identical to the original is dropped."""
    if not isinstance(bullet_rewrites_raw, list):
        return []

    resume_norm = _normalize_for_matching(resume_text or "")
    checked = []
    for item in bullet_rewrites_raw:
        if not isinstance(item, dict):
            continue
        original, rewrite, skill = item.get("original"), item.get("rewrite"), item.get("skill")
        if not all(isinstance(x, str) for x in (original, rewrite, skill)):
            continue
        original, rewrite, skill = original.strip(), rewrite.strip(), skill.strip()
        if not original or not rewrite or not skill or rewrite == original:
            continue
        if not evidence_found(original, resume_norm):
            continue
        if not _numbers_in(rewrite) <= _numbers_in(original):
            continue
        original_norm = _normalize_for_matching(original)
        rewrite_norm = _normalize_for_matching(rewrite)
        if not _alias_terms_in(rewrite_norm) <= _alias_terms_in(original_norm):
            continue

        checked.append({
            "original": original[:300],
            "rewrite": rewrite[:300],
            "skill": normalize_skill(skill)[:60],
        })
        if len(checked) == 3:
            break
    return checked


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


def _impact_label(points_gain):
    """Thresholds: >=10 points -> high, >=4 -> medium, otherwise low."""
    if points_gain >= 10:
        return "high"
    if points_gain >= 4:
        return "medium"
    return "low"


def compute_points_gain(target, required_skills, breakdown):
    """Same weights as the score formula, and only for a target with a real gap to close:
    - "years": closing the years gap raises both the 20 experience points and the
      seniority multiplier (which scales skills_points and role_fit_points too), so the
      gain is (skills_points + role_fit_points) * (1 - seniority_multiplier) plus the
      shortfall in the 20 experience points. None if there is no years gap
      (years_required missing/0, or years_shown already meets it).
    - "role": seniority_multiplier * (10 - role_fit_points), or None if role_fit is
      already 2 (nothing to gain).
    - a skill name: its share of the 70 skill points (scaled by the seniority multiplier,
      like the real score is) if it is an unmatched required_skills entry, a missing
      required skill's gain is bigger than a missing preferred one (weight 1.0 vs 0.2).
      None if the skill is already matched (no "show it better" filler) or not a real
      required_skills entry (covers an unknown skill, and "format").
    None means the caller drops that suggestion - there are no other fixed values."""
    if target == "years":
        years_required = breakdown["years_required"]
        years_shown = breakdown["years_shown"] or 0
        if not years_required or years_shown >= years_required:
            return None
        gain = (breakdown["skills_points"] + breakdown["role_fit_points"]) * (1.0 - breakdown["seniority_multiplier"])
        gain += 20.0 - breakdown["experience_points"]
        return max(0.0, gain)

    if target == "role":
        if breakdown["role_fit"] >= 2:
            return None
        return breakdown["seniority_multiplier"] * (10.0 - breakdown["role_fit_points"])

    for item in required_skills:
        if item["skill"].lower() == target.lower():
            if item["matched"]:
                return None
            weight = LEVEL_WEIGHT.get(item["level"], LEVEL_WEIGHT["required"])
            total_weight = sum(LEVEL_WEIGHT.get(s["level"], LEVEL_WEIGHT["required"]) for s in required_skills)
            if total_weight <= 0:
                return 0.0
            return breakdown["seniority_multiplier"] * 70.0 * weight / total_weight
    return None


def clean_suggestions(suggestions_raw, required_skills=None, breakdown=None, score=0, is_valid=True):
    parsed = []
    for item in suggestions_raw if isinstance(suggestions_raw, list) else []:
        if isinstance(item, dict):
            text, target = item.get("text"), item.get("target")
        elif isinstance(item, str):
            text, target = item, None
        else:
            continue
        if not isinstance(text, str) or not text.strip():
            continue
        parsed.append({"text": text.strip()[:300], "target": target if isinstance(target, str) else None})
        if len(parsed) == 30:  # cap before dedupe/sort so one huge list can't blow up either
            break

    if not is_valid or required_skills is None or breakdown is None:
        # Keep current (simple) behaviour: no target validation or points_gain, just
        # dedupe and cap, so shape stays consistent with the valid path below.
        seen = set()
        out = []
        for item in parsed:
            key = item["text"].lower()
            if key in seen:
                continue
            seen.add(key)
            out.append({"text": item["text"], "target": item["target"] or "", "points_gain": 0.0, "impact": "low"})
            if len(out) == 5:
                break
        return out

    seen = set()
    ranked = []
    for item in parsed:
        target = item["target"].strip() if item["target"] else ""
        if not target:
            continue
        key = item["text"].lower()
        if key in seen:
            continue
        gain = compute_points_gain(target, required_skills, breakdown)
        if gain is None:
            continue
        if score >= 90 and gain <= 0:
            continue
        seen.add(key)
        ranked.append({
            "text": item["text"],
            "target": target,
            "points_gain": round(gain, 2),
            "impact": _impact_label(gain),
        })

    ranked.sort(key=lambda s: s["points_gain"], reverse=True)
    return ranked[:5]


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
    suggestions = clean_suggestions(raw.get("suggestions"), required_skills, breakdown, score, is_valid)
    bullet_rewrites = check_bullet_rewrites(raw.get("bullet_rewrites"), resume_text) if BULLET_REWRITES_ENABLED else []

    return {
        "score": score,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "suggestions": [s["text"] for s in suggestions],
        "required_skills": required_skills,
        "suggestions_detail": suggestions,
        "score_breakdown": breakdown,
        "score_reasons": reasons,
        "bullet_rewrites": bullet_rewrites,
    }
