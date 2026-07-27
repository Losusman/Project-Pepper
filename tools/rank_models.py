"""Run Pepper's protocol-v2 benchmark without touching production routing licenses.

Examples:
  python tools/rank_models.py --provider ollama --model qwen2.5:3b
  python tools/rank_models.py --provider openrouter \
      --model qwen/qwen3-30b-a3b-instruct-2507 --model google/gemma-4-26b-a4b-it
"""
import argparse
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _safe_name(model):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", model).strip("_")


def _openrouter_key():
    from backend.pepper.governance import crypto
    path = os.path.join(ROOT, "Open Router API.txt")
    if not os.path.exists(path):
        raise RuntimeError("Open Router API.txt is missing")
    with open(path, encoding="utf-8-sig") as fh:
        key = crypto.extract_key(fh.read())
    if not key:
        raise RuntimeError("OpenRouter key could not be extracted")
    return key


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=("ollama", "openrouter"), required=True)
    ap.add_argument("--model", action="append", required=True)
    ap.add_argument("--task")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--output-dir", default=os.path.join("books", "model_rankings"))
    args = ap.parse_args()

    from backend.pepper.config import load
    from backend.pepper.navigator import llm_client, model_shadow

    cfg = load(ROOT)
    out_dir = os.path.join(ROOT, args.output_dir)
    os.makedirs(out_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ")
    results = []
    for model in args.model:
        if args.provider == "ollama":
            client = llm_client.DeepSeekClient(
                api_key="local", model=model,
                base_url="http://127.0.0.1:11434/v1",
                supports_json_mode=False)
        else:
            client = llm_client.DeepSeekClient(
                api_key=_openrouter_key(), model=model,
                base_url="https://openrouter.ai/api/v1",
                supports_json_mode=False)
        print("running %s (%s)..." % (model, args.provider), flush=True)
        report = model_shadow.run(
            ROOT, cfg, limit=args.limit, client=client, only_task=args.task,
            write_license=False)
        path = os.path.join(
            out_dir, "%s_%s_%s.json" % (stamp, args.provider, _safe_name(model)))
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1, default=str)
        row = {"model": model, "provider": args.provider, "path": path,
               "tasks": report.get("tasks", {})}
        results.append(row)
        print("saved %s" % path, flush=True)

    summary_path = os.path.join(out_dir, "%s_%s_summary.json" % (stamp, args.provider))
    with open(summary_path, "w", encoding="utf-8") as fh:
        json.dump({"generated_at": stamp, "protocol_version": 2,
                   "results": results}, fh, indent=1, default=str)
    print("summary %s" % summary_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
