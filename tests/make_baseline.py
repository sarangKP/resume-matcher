"""
Runs every fixture in tests/fixtures/ through the current prompt/model and
records score, matched/missing skills, suggestions and token usage to
tests/after_step3.json. Compare this against tests/baseline.json (captured
before the Step 3 score-in-code change) to see what the refactor changed.

Needs GEMINI_API_KEY and GROQ_API_KEY in the environment. Falls back to Groq
only if Gemini fails, same as the Lambda does.
"""
import glob
import json
import os
import sys
import time

sys.path.insert(0, "src")

import llm  # noqa: E402  (reaches into _open/_sse_events to also capture usage)
from prompt import SYSTEM_PROMPT, RESPONSE_SCHEMA, build_user_prompt  # noqa: E402
from validate import clean_result  # noqa: E402

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures")
OUT_PATH = os.path.join(os.path.dirname(__file__), "after_step3.json")


def run_gemini(api_key, resume, jd):
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"parts": [{"text": build_user_prompt(resume, jd)}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": RESPONSE_SCHEMA,
        },
    }
    resp = llm._open(llm.GEMINI_URL, {"x-goog-api-key": api_key}, body)
    text = ""
    usage = None
    for data in llm._sse_events(resp):
        if "usageMetadata" in data:
            usage = data["usageMetadata"]
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError):
            continue
        for part in parts:
            if part.get("thought"):
                continue
            text += part.get("text") or ""
    return json.loads(text), {
        "input_tokens": usage.get("promptTokenCount") if usage else None,
        "output_tokens": usage.get("candidatesTokenCount") if usage else None,
    }


def run_groq(api_key, resume, jd):
    system = SYSTEM_PROMPT + "\n\nReturn ONLY valid JSON matching this schema:\n" + json.dumps(RESPONSE_SCHEMA)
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
    for data in llm._sse_events(resp):
        if data.get("usage"):
            usage = data["usage"]
        try:
            text += data["choices"][0]["delta"].get("content") or ""
        except (KeyError, IndexError, AttributeError):
            continue
    return json.loads(text), {
        "input_tokens": usage.get("prompt_tokens") if usage else None,
        "output_tokens": usage.get("completion_tokens") if usage else None,
    }


def run_one(gemini_key, groq_key, resume, jd):
    try:
        raw, tokens = run_gemini(gemini_key, resume, jd)
        return raw, tokens, "gemini"
    except Exception as e:
        print(f"  gemini failed ({type(e).__name__}: {e}), trying groq")
        raw, tokens = run_groq(groq_key, resume, jd)
        return raw, tokens, "groq"


def main():
    gemini_key = os.environ.get("GEMINI_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")
    if not gemini_key or not groq_key:
        print("GEMINI_API_KEY and/or GROQ_API_KEY not set in the environment. Stopping.")
        sys.exit(1)

    fixture_paths = sorted(glob.glob(os.path.join(FIXTURES_DIR, "*.json")))
    if not fixture_paths:
        print(f"No fixtures found in {FIXTURES_DIR}")
        sys.exit(1)

    baseline = {}
    for path in fixture_paths:
        name = os.path.splitext(os.path.basename(path))[0]
        with open(path) as f:
            pair = json.load(f)

        print(f"{name} ...", end=" ", flush=True)
        raw, tokens, provider = run_one(gemini_key, groq_key, pair["resume"], pair["jd"])
        result = clean_result(raw, pair["resume"])
        baseline[name] = {
            "provider": provider,
            "tokens": tokens,
            **result,
        }
        print(f"provider={provider} score={result['score']} tokens={tokens}")
        time.sleep(5)  # stay well under rate limits

    with open(OUT_PATH, "w") as f:
        json.dump(baseline, f, indent=2)
    print(f"\nWrote {OUT_PATH}")


if __name__ == "__main__":
    main()
