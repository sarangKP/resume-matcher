import re

from validate import _TOKEN_CHAR, _normalize_text

# Maps a detected role name to its file under src/skill/roles/. "generic" has no file.
ROLE_FILES = {
    "ml_ai": "ml_ai.md",
    "data_engineering": "data_engineering.md",
    "backend": "backend.md",
}

# Role-distinctive terms only. Shared tools (Docker, AWS, Kubernetes, Redis, SQL) are left
# out on purpose - they appear across roles and would not help tell them apart.
KEYWORDS = {
    "ml_ai": [
        "machine learning", "ml engineer", "deep learning", "pytorch", "tensorflow",
        "scikit-learn", "model training", "model deployment", "data scientist",
        "computer vision", "nlp", "llm", "sagemaker", "vertex ai", "mlflow",
        "neural network", "embeddings",
    ],
    "data_engineering": [
        "data engineer", "etl", "elt", "airflow", "data pipeline",
        "spark", "kafka", "data warehouse", "snowflake", "bigquery", "redshift",
        "dbt", "data lake", "analytics engineer", "dagster", "prefect",
    ],
    "backend": [
        "backend engineer", "backend experience", "web framework", "fastapi", "flask",
        "django", "postgresql", "rest api", "api engineer", "microservice",
        "graphql", "server-side", "express.js", "expressjs",
    ],
}

MIN_HITS = 3       # top role needs at least this many keyword hits on the JD
MIN_RATIO = 1.5    # ...and at least this many times the second-place role's hits


def _count_hits(jd_norm, keywords):
    total = 0
    for kw in keywords:
        pattern = rf"(?<!{_TOKEN_CHAR}){re.escape(_normalize_text(kw))}(?!{_TOKEN_CHAR})"
        total += len(re.findall(pattern, jd_norm))
    return total


def detect_role(jd_text):
    """Keyword counts on the JD only (never the resume), whole-word, case-insensitive.
    No LLM call. Returns "generic" unless one role is a clear winner."""
    jd_norm = _normalize_text(jd_text or "")
    if not jd_norm:
        return "generic"

    counts = {role: _count_hits(jd_norm, kws) for role, kws in KEYWORDS.items()}
    ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
    top_role, top_count = ranked[0]
    second_count = ranked[1][1] if len(ranked) > 1 else 0

    if top_count >= MIN_HITS and (second_count == 0 or top_count >= MIN_RATIO * second_count):
        return top_role
    return "generic"
