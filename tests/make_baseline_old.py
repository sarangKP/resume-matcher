"""
Runs every fixture in tests/fixtures/ through the ORIGINAL (pre-Step-3) prompt,
schema and clean_result logic, and records the result to tests/baseline.json.
This is the "before" snapshot to compare tests/after_step3.json against.

Deliberately does not import the current src/prompt.py or src/validate.py -
the system prompt (from tests/old_system_prompt.txt), RESPONSE_SCHEMA and
clean_result below are copied inline from `git show HEAD:src/prompt.py` and
`git show HEAD:src/validate.py` (the state before any of this refactor),
so this script keeps working even after prompt.py/validate.py change again.

Needs GEMINI_API_KEY and GROQ_API_KEY in the environment. Retry behaviour
mirrors src/llm.py's analyze_stream: 2 attempts per provider (1 second sleep
between them), retrying on 429/5xx and on invalid JSON, then falls back to
Groq. On a JSON failure the raw text, finishReason and chunk count are saved
to tests/failures/<fixture>.txt for debugging (fixtures are fake data).
Deliberately does not import src/llm.py either, since llm.py itself imports
the current src/prompt.py - the HTTP/SSE plumbing below is copied inline
from `git show HEAD:src/llm.py` (unchanged by the refactor).

If tests/private/ exists, its fixtures are also run, but their results go
to tests/baseline_private.json instead - never mixed into the committed
file - and JSON-parse failures on them are never written to tests/failures/.
Only the fixture's file name is ever printed; its resume/JD text is not.
"""
import glob
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures")
PRIVATE_DIR = os.path.join(os.path.dirname(__file__), "private")
FAILURES_DIR = os.path.join(os.path.dirname(__file__), "failures")
OUT_PATH = os.path.join(os.path.dirname(__file__), "baseline.json")
PRIVATE_OUT_PATH = os.path.join(os.path.dirname(__file__), "baseline_private.json")
OLD_PROMPT_PATH = os.path.join(os.path.dirname(__file__), "old_system_prompt.txt")

with open(OLD_PROMPT_PATH, encoding="utf-8") as f:
    SYSTEM_PROMPT = f.read()

# Copied from `git show HEAD:src/llm.py`.
GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_URL = (
    f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}"
    ":streamGenerateContent?alt=sse"
)
GROQ_MODEL = "openai/gpt-oss-120b"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
RETRY_CODES = {429, 500, 502, 503, 504}


class LLMError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _open(url, headers, body):
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "resume-matcher/1.0", **headers},
        method="POST",
    )
    try:
        return urllib.request.urlopen(req, timeout=25)
    except urllib.error.HTTPError as e:
        raise LLMError(f"HTTP error {e.code}", status=e.code)
    except (urllib.error.URLError, TimeoutError):
        raise LLMError("Could not reach provider")


def _sse_events(resp):
    try:
        for raw in resp:
            line = raw.decode("utf-8").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                return
            try:
                yield json.loads(payload)
            except json.JSONDecodeError:
                raise LLMError("Bad data in stream")
    except (OSError, http.client.HTTPException):
        raise LLMError("Stream broke")
    finally:
        resp.close()

# Copied from `git show HEAD:src/prompt.py`.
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


def build_user_prompt(resume, jd):
    return (
        "=== RESUME START ===\n"
        f"{resume}\n"
        "=== RESUME END ===\n\n"
        "=== JD START ===\n"
        f"{jd}\n"
        "=== JD END ==="
    )


# Copied from `git show HEAD:src/validate.py`.
def clean_list(value, max_items, max_len):
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if isinstance(item, str) and item.strip():
            out.append(item.strip()[:max_len])
        if len(out) == max_items:
            break
    return out


def clean_result(raw):
    if not isinstance(raw, dict):
        raw = {}

    try:
        score = int(raw.get("score", 0))
    except (TypeError, ValueError):
        score = 0
    score = max(0, min(100, score))

    return {
        "score": score,
        "matched_skills": clean_list(raw.get("matched_skills"), 30, 60),
        "missing_skills": clean_list(raw.get("missing_skills"), 30, 60),
        "suggestions": clean_list(raw.get("suggestions"), 5, 300),
    }


def save_failure(fixture_name, provider, attempt, raw_text, finish_reason, chunk_count):
    os.makedirs(FAILURES_DIR, exist_ok=True)
    path = os.path.join(FAILURES_DIR, f"{fixture_name}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"fixture: {fixture_name}\n")
        f.write(f"provider: {provider}\n")
        f.write(f"attempt: {attempt}\n")
        f.write(f"finish_reason: {finish_reason}\n")
        f.write(f"chunk_count: {chunk_count}\n")
        f.write("--- raw text ---\n")
        f.write(raw_text)


def run_gemini(api_key, resume, jd, fixture_name, attempt, private):
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"parts": [{"text": build_user_prompt(resume, jd)}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": RESPONSE_SCHEMA,
        },
    }
    resp = _open(GEMINI_URL, {"x-goog-api-key": api_key}, body)
    text = ""
    usage = None
    finish_reason = None
    chunk_count = 0
    for data in _sse_events(resp):
        chunk_count += 1
        if "usageMetadata" in data:
            usage = data["usageMetadata"]
        try:
            candidate = data["candidates"][0]
        except (KeyError, IndexError):
            continue
        if candidate.get("finishReason"):
            finish_reason = candidate["finishReason"]
        try:
            parts = candidate["content"]["parts"]
        except KeyError:
            continue
        for part in parts:
            if part.get("thought"):
                continue
            text += part.get("text") or ""
    tokens = {
        "input_tokens": usage.get("promptTokenCount") if usage else None,
        "output_tokens": usage.get("candidatesTokenCount") if usage else None,
    }
    try:
        return json.loads(text), tokens
    except json.JSONDecodeError:
        if not private:
            save_failure(fixture_name, "gemini", attempt, text, finish_reason, chunk_count)
        raise LLMError("Model did not return valid JSON")


def run_groq(api_key, resume, jd, fixture_name, attempt, private):
    system = SYSTEM_PROMPT + "\n\nReturn ONLY valid JSON matching this schema:\n" + json.dumps(RESPONSE_SCHEMA)
    body = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": build_user_prompt(resume, jd)},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
        "reasoning_effort": "low",
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    resp = _open(GROQ_URL, {"Authorization": f"Bearer {api_key}"}, body)
    text = ""
    usage = None
    finish_reason = None
    chunk_count = 0
    for data in _sse_events(resp):
        chunk_count += 1
        if data.get("usage"):
            usage = data["usage"]
        try:
            choice = data["choices"][0]
        except (KeyError, IndexError):
            continue
        if choice.get("finish_reason"):
            finish_reason = choice["finish_reason"]
        try:
            text += choice["delta"].get("content") or ""
        except AttributeError:
            continue
    tokens = {
        "input_tokens": usage.get("prompt_tokens") if usage else None,
        "output_tokens": usage.get("completion_tokens") if usage else None,
    }
    try:
        return json.loads(text), tokens
    except json.JSONDecodeError:
        if not private:
            save_failure(fixture_name, "groq", attempt, text, finish_reason, chunk_count)
        raise LLMError("Model did not return valid JSON")


def run_fixture(gemini_key, groq_key, resume, jd, fixture_name, private=False):
    """2 attempts per provider (1s sleep between), retrying on 429/5xx and invalid
    JSON, then falls through to the next provider - same policy as analyze_stream."""
    providers = [
        ("gemini", run_gemini, gemini_key),
        ("groq", run_groq, groq_key),
    ]
    last_error = None

    for name, fn, key in providers:
        for attempt in (1, 2):
            try:
                raw, tokens = fn(key, resume, jd, fixture_name, attempt, private)
                return raw, tokens, name
            except LLMError as e:
                last_error = e
                print(f"  {name} attempt {attempt} failed: {e} (status={e.status})")
                if e.status is not None and e.status not in RETRY_CODES:
                    break  # 400/401/403/404: retrying will not help
                if attempt == 1:
                    time.sleep(1)
        print(f"  giving up on {name}")

    raise last_error or LLMError("No provider worked")


def main():
    gemini_key = os.environ.get("GEMINI_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")
    if not gemini_key or not groq_key:
        print("GEMINI_API_KEY and/or GROQ_API_KEY not set in the environment. Stopping.")
        sys.exit(1)

    fixture_paths = [(p, False) for p in sorted(glob.glob(os.path.join(FIXTURES_DIR, "*.json")))]
    if os.path.isdir(PRIVATE_DIR):
        private_paths = sorted(glob.glob(os.path.join(PRIVATE_DIR, "*.json")))
        if private_paths:
            print(f"Found {len(private_paths)} fixture(s) in tests/private/ - their content is never printed/logged.")
        fixture_paths += [(p, True) for p in private_paths]
    if not fixture_paths:
        print(f"No fixtures found in {FIXTURES_DIR}")
        sys.exit(1)

    baseline = {}
    private_results = {}
    groq_fallbacks = []
    for path, private in fixture_paths:
        name = os.path.splitext(os.path.basename(path))[0]
        with open(path) as f:
            pair = json.load(f)

        print(f"{name} ...", end=" ", flush=True)
        start = time.monotonic()
        raw, tokens, provider = run_fixture(gemini_key, groq_key, pair["resume"], pair["jd"], name, private)
        seconds = round(time.monotonic() - start, 2)
        if provider != "gemini":
            groq_fallbacks.append(name)
        result = clean_result(raw)
        entry = {
            "provider": provider,
            "tokens": tokens,
            "seconds": seconds,
            **result,
        }
        (private_results if private else baseline)[name] = entry
        print(f"provider={provider} score={result['score']} tokens={tokens} seconds={seconds}")
        time.sleep(5)  # stay well under rate limits

    with open(OUT_PATH, "w") as f:
        json.dump(baseline, f, indent=2)
    print(f"\nWrote {OUT_PATH}")

    if private_results:
        with open(PRIVATE_OUT_PATH, "w") as f:
            json.dump(private_results, f, indent=2)
        print(f"Wrote {PRIVATE_OUT_PATH} (gitignored, not the committed file)")

    if groq_fallbacks:
        print(f"WARNING: {len(groq_fallbacks)} fixture(s) were answered by Groq, not Gemini: {groq_fallbacks}")


if __name__ == "__main__":
    main()
