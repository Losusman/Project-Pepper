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

# DeepSeek retired `deepseek-chat` (the API now answers 400: "supported API model
# names are deepseek-v4-pro or deepseek-v4-flash"). The v4 models THINK by default —
# they spend completion tokens on reasoning_content before emitting content, so
# Pepper's deliberately tight budgets (80-220 tokens) truncated every answer into
# junk. Pepper's LLM is a CLERK doing narrow extraction, not a deliberator: thinking
# is disabled by default, which restores the old economics (30 vs 123 tokens on the
# same probe) and keeps every existing max_tokens correct.
DEEPSEEK_MODEL = "deepseek-v4-flash"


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

    def __init__(self, key_path=None, model=DEEPSEEK_MODEL, api_key=None,
                 base_url=None, supports_json_mode=True, thinking=None, extra=None):
        self._key = api_key or (_read_key(key_path) if key_path else "local")
        self.model = model
        # provider-specific body fields, sent as given - e.g. OpenRouter's
        # {"provider": {"data_collection": "deny"}} so only providers that neither store
        # nor train on the prompt may serve it
        self.extra = dict(extra or {})
        self.url = (base_url.rstrip("/") + "/chat/completions") if base_url \
            else DEEPSEEK_URL
        self.supports_json_mode = supports_json_mode
        self.thinking = thinking          # None = never send the key (foreign servers
        self.calls = 0                    # 400 on unknown fields); False = disabled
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

    #: Seconds a single attempt may wait. The switchboard passes a SMALLER number when
    #: the row's budget has less than this left - see navigator/budget.py. It was a bare
    #: literal inside `urlopen`, which meant no caller could ever shorten it, and a row
    #: asking four questions through a retrying switchboard could wait sixteen minutes
    #: without a single line of code choosing to.
    TIMEOUT = 120

    def chat_json(self, system, user, max_tokens=300, timeout=None):
        body = {"model": self.model,
                "messages": [{"role": "system", "content": system + _JSON_GUARD},
                             {"role": "user", "content": user}],
                "temperature": 0, "max_tokens": max_tokens}
        if self.supports_json_mode:                     # some local servers reject it
            body["response_format"] = {"type": "json_object"}
        if self.thinking is not None:
            body["thinking"] = {"type": "enabled" if self.thinking else "disabled"}
        for k, v in self.extra.items():
            body.setdefault(k, v)
        req = urllib.request.Request(
            self.url, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {self._key}",
                     "Content-Type": "application/json"},
        )
        wait = self.TIMEOUT if timeout is None else float(timeout)
        if wait <= 0:
            raise TimeoutError("no time left in this row's budget to call %s" % self.model)
        with urllib.request.urlopen(req, timeout=wait) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.calls += 1
        usage = data.get("usage") or {}
        self.tokens_in += usage.get("prompt_tokens", 0) or 0
        self.tokens_out += usage.get("completion_tokens", 0) or 0
        choice = data["choices"][0]
        out = self._parse_json(choice["message"].get("content") or "")
        if "_raw" in out and choice.get("finish_reason") == "length":
            # A TRUNCATED answer is a failure, not knowledge. Pepper has the scar:
            # silently-parsed junk fossilises in the learned stores. Raise, so the
            # switchboard fails over and the callsite's deterministic fallback runs.
            raise ValueError("model output truncated at max_tokens=%d (model %s)"
                             % (max_tokens, self.model))
        return out

    # Published cache-miss rates for the RETIRED deepseek-chat; v4 pricing is not yet
    # confirmed, so this figure is indicative only — update both numbers together.
    RATE_IN_PER_M, RATE_OUT_PER_M = 0.27, 1.10

    def cost_estimate_usd(self):
        return (self.tokens_in / 1e6 * self.RATE_IN_PER_M
                + self.tokens_out / 1e6 * self.RATE_OUT_PER_M)


def make_client(root, cfg):
    """Build the chat client from the config `llm` block. Defaults preserve today's
    DeepSeek behaviour byte for byte; an OpenAI-compatible block points the SAME
    client at Ollama/vLLM/anything:

        "llm": {"provider": "deepseek"}                              (default)
        "llm": {"provider": "deepseek", "model": "deepseek-v4-pro",
                "thinking": true}                    (deliberation, wider budgets)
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
                              model=block.get("model", DEEPSEEK_MODEL),
                              thinking=bool(block.get("thinking", False)))
    key = crypto.get_api_key(root, block["key_name"]) if block.get("key_name") else "local"
    return DeepSeekClient(api_key=key or "local",
                          model=block.get("model", "llama3.1:8b"),
                          base_url=block.get("base_url", "http://127.0.0.1:11434/v1"),
                          supports_json_mode=bool(block.get("supports_json_mode", False)))
