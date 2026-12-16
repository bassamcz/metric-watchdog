"""LLM context for one alert day: which segment moved and why. Strict JSON, cached on disk.

Every reply is saved in results/llm_cache.json under a hash of (model, prompt), so the eval
re-runs offline with no API key. LIVE=1 calls the API for prompts not in the cache.
"""
import hashlib
import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "results", "llm_cache.json")
PROVIDER = os.environ.get("PROVIDER", "deepseek")
MODEL = os.environ.get("MODEL") or {"deepseek": "deepseek-flash"}.get(PROVIDER, "claude-sonnet-5-5")
CAUSES = ["drop", "spike", "drift", "broken_data", "noise"]

PROMPT = """You triage a daily business-metrics alert for an online shop. Below: the metrics that
crossed the alert threshold today, then each segment's last 10 days with its usual level
(median of the 28 days before). Decide which single segment explains the alert and why.

Causes:
- drop: a segment fell sharply and stays low for days
- spike: a segment jumped up, usually for one day
- drift: a segment has been sliding gradually for a week or more
- broken_data: a segment's numbers look like a data problem (for example exactly zero), not real behaviour
- noise: normal variation, no real issue

Reply with JSON only: {{"dimension": "traffic_source" or "country" or "none", "segment": "<name or none>",
"cause": one of {causes}, "real_issue": true or false, "explanation": "<one sentence>"}}

{body}"""


def _cache():
    return json.load(open(CACHE)) if os.path.exists(CACHE) else {}


def _key(prompt):
    return hashlib.sha256(f"{MODEL}\n{prompt}".encode()).hexdigest()[:16]


def _client():
    import anthropic
    if PROVIDER == "deepseek":
        key = os.environ.get("DEEPSEEK_API_KEY") or subprocess.run(
            ["security", "find-generic-password", "-s", "Deepseek", "-w"], capture_output=True, text=True).stdout.strip()
        return anthropic.Anthropic(api_key=key, base_url="https://api.deepseek.com/anthropic")
    key = os.environ.get("ANTHROPIC_API_KEY") or subprocess.run(
        ["security", "find-generic-password", "-s", "anthropic", "-w"], capture_output=True, text=True).stdout.strip()
    return anthropic.Anthropic(api_key=key)


def prompt(body):
    return PROMPT.format(causes=CAUSES, body=body)


def context(body, live=os.environ.get("LIVE") == "1"):
    """Parsed JSON reply, or None when the prompt is not cached and LIVE is off."""
    p = prompt(body)
    cache, key = _cache(), _key(p)
    if key not in cache:
        if not live:
            return None
        extra = {} if PROVIDER == "deepseek" else {"output_config": {"effort": "low"}}  # a short classification
        msg = _client().messages.create(model=MODEL, max_tokens=2000, messages=[{"role": "user", "content": p}], **extra)
        cache = _cache()  # re-read: another process may have written
        cache[key] = {"model": MODEL, "text": "".join(b.text for b in msg.content if b.type == "text"),
                      "usage": [msg.usage.input_tokens, msg.usage.output_tokens]}
        json.dump(cache, open(CACHE, "w"), indent=1)
    text = cache[key]["text"]
    try:  # a reply that is not JSON counts as wrong, not as a crash
        return json.loads(text[text.index("{"):text.rindex("}") + 1])
    except ValueError:
        return {"dimension": "none", "segment": "none", "cause": "unparsed", "real_issue": True, "explanation": text[:200]}
