"""DeepSeek client — the live Navigator's LLM.

Reads the API key from a file at runtime (never hardcoded, never logged), calls
the DeepSeek chat API (OpenAI-compatible) over stdlib urllib (no pip deps), asks
for JSON-mode responses, and tracks token usage so the cost is always visible.
Provider-agnostic shape: change URL/model for any OpenAI-compatible endpoint
(incl. a self-hosted DeepSeek in the EU per the GDPR note).
"""
import json
import os
import re
import time
import urllib.request

DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"


def _read_key(key_path, attempts=4):
    """Robust read — OneDrive Files-On-Demand can leave the file dehydrated, so a
    direct open() may FileNotFound until it rehydrates. Nudge it and retry."""
    last = None
    for _ in range(attempts):
        try:
            with open(key_path, encoding="utf-8") as fh:
                key = fh.read().strip()
            if key:
                return key
        except FileNotFoundError as e:
            last = e
            try:
                os.listdir(os.path.dirname(key_path))  # forces OneDrive to rehydrate
            except Exception:
                pass
            time.sleep(1.0)
    raise last or FileNotFoundError(key_path)


class DeepSeekClient:
    def __init__(self, key_path=None, model="deepseek-chat", api_key=None):
        self._key = api_key or _read_key(key_path)      # api_key: from the encrypted store
        self.model = model
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0

    def chat_json(self, system, user, max_tokens=300):
        payload = json.dumps({
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }).encode("utf-8")
        req = urllib.request.Request(
            DEEPSEEK_URL, data=payload, method="POST",
            headers={"Authorization": f"Bearer {self._key}",
                     "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.calls += 1
        usage = data.get("usage", {})
        self.tokens_in += usage.get("prompt_tokens", 0)
        self.tokens_out += usage.get("completion_tokens", 0)
        content = data["choices"][0]["message"]["content"]
        try:
            return json.loads(content)
        except Exception:
            m = re.search(r"\{.*\}", content, re.S)
            return json.loads(m.group(0)) if m else {"_raw": content}

    def cost_estimate_usd(self):
        """Approximate (deepseek-chat cache-miss rates ~ $0.27/M in, $1.10/M out)."""
        return self.tokens_in / 1e6 * 0.27 + self.tokens_out / 1e6 * 1.10
