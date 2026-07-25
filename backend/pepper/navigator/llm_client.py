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


# The universal anti-slop guard — appended to EVERY system prompt centrally, so no
# callsite and no model can drift back into conversational JSON.
_JSON_GUARD = (" Return ONLY valid JSON. No markdown code fences, no conversational "
               "text, no explanations. Use null for anything you cannot determine.")


class DeepSeekClient:
    """OpenAI-compatible chat-completions client (stdlib). Despite the name it talks
    to ANY compatible endpoint — DeepSeek by default, Ollama/vLLM/llama.cpp at a
    local base_url for the open-model path. One client, many providers."""

    def __init__(self, key_path=None, model="deepseek-chat", api_key=None,
                 base_url=None, supports_json_mode=True):
        self._key = api_key or (_read_key(key_path) if key_path else "local")
        self.model = model
        self.url = (base_url.rstrip("/") + "/chat/completions") if base_url \
            else DEEPSEEK_URL
        self.supports_json_mode = supports_json_mode
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0

    @staticmethod
    def _parse_json(content):
        """Fence-proof, prose-proof JSON extraction — the last line of the anti-slop
        defence for models that ignore the guard."""
        try:
            return json.loads(content)
        except Exception:
            m = re.search(r"\{.*\}", content, re.S)
            if m:
                try:
                    return json.loads(m.group(0))
                except Exception:
                    pass
            return {"_raw": content}

    def chat_json(self, system, user, max_tokens=300):
        body = {"model": self.model,
                "messages": [{"role": "system", "content": system + _JSON_GUARD},
                             {"role": "user", "content": user}],
                "temperature": 0, "max_tokens": max_tokens}
        if self.supports_json_mode:                     # some local servers reject it
            body["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(
            self.url, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {self._key}",
                     "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.calls += 1
        usage = data.get("usage") or {}
        self.tokens_in += usage.get("prompt_tokens", 0) or 0
        self.tokens_out += usage.get("completion_tokens", 0) or 0
        return self._parse_json(data["choices"][0]["message"]["content"])

    def cost_estimate_usd(self):
        """Approximate (deepseek-chat cache-miss rates ~ $0.27/M in, $1.10/M out)."""
        return self.tokens_in / 1e6 * 0.27 + self.tokens_out / 1e6 * 1.10


def make_client(root, cfg):
    """Build the chat client from the config `llm` block. Defaults preserve today's
    DeepSeek behaviour byte for byte; an OpenAI-compatible block points the SAME
    client at Ollama/vLLM/anything:

        "llm": {"provider": "deepseek"}                              (default)
        "llm": {"provider": "openai-compatible",
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "llama3.1:8b", "key_name": "",
                "supports_json_mode": false}
    """
    from ..governance import crypto
    block = dict(getattr(cfg, "llm", None) or {})
    provider = block.get("provider", "deepseek")
    if provider == "deepseek":
        return DeepSeekClient(api_key=crypto.get_api_key(root, "deepseek"),
                              model=block.get("model", "deepseek-chat"))
    key = crypto.get_api_key(root, block["key_name"]) if block.get("key_name") else "local"
    return DeepSeekClient(api_key=key or "local",
                          model=block.get("model", "llama3.1:8b"),
                          base_url=block.get("base_url", "http://127.0.0.1:11434/v1"),
                          supports_json_mode=bool(block.get("supports_json_mode", False)))
