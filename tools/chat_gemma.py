"""Terminal chat for hosted Gemma models.

Usage:
  # OpenRouter Gemma 3
  set OPENROUTER_API_KEY=sk-or-...
  py tools/chat_gemma.py --provider openrouter --model google/gemma-3-27b-it

  # Google Gemini API hosted Gemma
  set GEMINI_API_KEY=...
  py tools/chat_gemma.py --provider google --model gemma-4-26b-a4b-it

The key is read from the environment and is never printed.
"""
import argparse
import json
import os
import sys
import urllib.parse
import urllib.request


def _post_json(url, body, headers=None, timeout=120):
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class OpenRouterChat:
    def __init__(self, model):
        self.model = model
        self.key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if not self.key:
            raise SystemExit("Missing OPENROUTER_API_KEY")
        self.messages = [
            {"role": "system", "content": "You are Gemma in a terminal chat. Be concise."}
        ]

    def ask(self, text, temperature=0.3, max_tokens=600):
        self.messages.append({"role": "user", "content": text})
        data = _post_json(
            "https://openrouter.ai/api/v1/chat/completions",
            {
                "model": self.model,
                "messages": self.messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
            {
                "Authorization": "Bearer " + self.key,
                "HTTP-Referer": "https://pepper.local",
                "X-Title": "Project Pepper Terminal",
            },
        )
        msg = data["choices"][0]["message"]["content"]
        self.messages.append({"role": "assistant", "content": msg})
        return msg


class GoogleGemmaChat:
    def __init__(self, model):
        self.model = model
        self.key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not self.key:
            raise SystemExit("Missing GEMINI_API_KEY")
        self.contents = []

    def ask(self, text, temperature=0.3, max_tokens=600):
        self.contents.append({"role": "user", "parts": [{"text": text}]})
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + urllib.parse.quote(self.model, safe="")
            + ":generateContent?key="
            + urllib.parse.quote(self.key, safe="")
        )
        data = _post_json(
            url,
            {
                "contents": self.contents,
                "generationConfig": {
                    "temperature": temperature,
                    "maxOutputTokens": max_tokens,
                },
            },
        )
        parts = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [])
        )
        msg = "".join(p.get("text", "") for p in parts).strip()
        self.contents.append({"role": "model", "parts": [{"text": msg}]})
        return msg or "(empty response)"


def main(argv):
    ap = argparse.ArgumentParser(description="Chat with Gemma from the terminal.")
    ap.add_argument("--provider", choices=("openrouter", "google"), default="openrouter")
    ap.add_argument("--model", default=None)
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--max-tokens", type=int, default=600)
    args = ap.parse_args(argv)

    if args.provider == "openrouter":
        model = args.model or "google/gemma-3-27b-it"
        bot = OpenRouterChat(model)
    else:
        model = args.model or "gemma-4-26b-a4b-it"
        bot = GoogleGemmaChat(model)

    print("Gemma terminal chat")
    print("provider=%s model=%s" % (args.provider, model))
    print("Type /exit to quit.\n")
    while True:
        try:
            text = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if text.lower() in ("/exit", "exit", "quit", "/quit"):
            return 0
        if not text:
            continue
        try:
            print("gemma> " + bot.ask(text, args.temperature, args.max_tokens) + "\n")
        except Exception as e:
            print("error> %s: %s\n" % (type(e).__name__, str(e)[:300]))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
