"""
Runs every fixture in tests/fixtures/ through the current prompt/model and
records score, matched/missing skills, suggestions, token usage, seconds
taken, the detected role (Step 4) and the model's raw parsed output (under
"raw", fake fixture data only) to tests/after_step3.json. Compare this
against tests/baseline.json (captured before the Step 3 score-in-code
change) to see what changed.

If tests/private/ exists, its fixtures (same {"resume", "jd"} JSON shape)
are also run, but their results go to tests/after_step3_private.json
instead - never mixed into the committed file - and JSON-parse failures
on them are never written to tests/failures/, since that would copy
quoted-back resume text into a debug file. Only the fixture's file name
is ever printed; resume/JD/raw-output text for private fixtures is not.

Needs GEMINI_API_KEY and GROQ_API_KEY in the environment. Retry behaviour
mirrors src/llm.py's analyze_stream: 2 attempts per provider (1 second sleep
between them), retrying on 429/5xx and on invalid JSON, then falls back to
Groq. On a JSON failure the raw text, finishReason and chunk count are saved
to tests/failures/<fixture>.txt for debugging (fixtures are fake data).
"""
import glob
import json
import os
import sys
import time

sys.path.insert(0, "src")

import llm  # noqa: E402  (reaches into _open/_sse_events to also capture usage)
from prompt import RESPONSE_SCHEMA, build_system_prompt, build_user_prompt  # noqa: E402
from roles import detect_role  # noqa: E402
from validate import clean_result  # noqa: E402

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures")
PRIVATE_DIR = os.path.join(os.path.dirname(__file__), "private")
FAILURES_DIR = os.path.join(os.path.dirname(__file__), "failures")
OUT_PATH = os.path.join(os.path.dirname(__file__), "after_step3.json")
PRIVATE_OUT_PATH = os.path.join(os.path.dirname(__file__), "after_step3_private.json")

LLMError = llm.LLMError
RETRY_CODES = llm.RETRY_CODES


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


def run_gemini(api_key, resume, jd, fixture_name, attempt, private, detected_role):
    body = {
        "systemInstruction": {"parts": [{"text": build_system_prompt(detected_role)}]},
        "contents": [{"parts": [{"text": build_user_prompt(resume, jd)}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": RESPONSE_SCHEMA,
        },
    }
    resp = llm._open(llm.GEMINI_URL, {"x-goog-api-key": api_key}, body)
    text = ""
    usage = None
    finish_reason = None
    chunk_count = 0
    for data in llm._sse_events(resp):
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


def run_groq(api_key, resume, jd, fixture_name, attempt, private, detected_role):
    system = (
        build_system_prompt(detected_role)
        + "\n\nReturn ONLY valid JSON matching this schema:\n"
        + json.dumps(RESPONSE_SCHEMA)
    )
    body = {
        "model": llm.GROQ_MODEL,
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
    resp = llm._open(llm.GROQ_URL, {"Authorization": f"Bearer {api_key}"}, body)
    text = ""
    usage = None
    finish_reason = None
    chunk_count = 0
    for data in llm._sse_events(resp):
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


def run_fixture(gemini_key, groq_key, resume, jd, fixture_name, private=False, detected_role="generic"):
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
                raw, tokens = fn(key, resume, jd, fixture_name, attempt, private, detected_role)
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

        detected_role = detect_role(pair["jd"])
        print(f"{name} (role={detected_role}) ...", end=" ", flush=True)
        start = time.monotonic()
        raw, tokens, provider = run_fixture(
            gemini_key, groq_key, pair["resume"], pair["jd"], name, private, detected_role
        )
        seconds = round(time.monotonic() - start, 2)
        if provider != "gemini":
            groq_fallbacks.append(name)
        result = clean_result(raw, pair["resume"], detected_role)
        entry = {
            "provider": provider,
            "tokens": tokens,
            "seconds": seconds,
            "raw": raw,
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
