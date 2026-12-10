"""Run from the repo root: .venv/bin/python -m scripts.compare_providers."""
import asyncio
import json
import os
import time
from statistics import median

from dotenv import load_dotenv

from app.rules.compiler import CompilationFailed, translate_batch


def cases():
    # Held-out synthetic paraphrases; the expected answers are never sent to a provider.
    return [
        ("A payment of at least 7000 Taka should be held for the analysts as card testing. Keep checking the rest.",
         {"fact": "event.amount", "op": "gte", "value": 7000}, "HOLD", "CARD_TESTING", False),
        ('If the payment memo contains any of these, ignoring case: "Cash", "টাকা", decline it as a social engineering scam and do not check any further rules.',
         {"fact": "event.memo", "op": "contains_any", "value": ["Cash", "টাকা"]},
         "DECLINE", "SOCIAL_ENGINEERING_SCAM", True),
        ("When the payee is new, approve it with no fraud reason and keep checking the rest.",
         {"fact": "counterparty.is_new", "op": "eq", "value": True}, "APPROVE", "NONE", False),
    ]


async def main(interval_seconds=0):
    load_dotenv()
    required = ("GEMINI_API_KEY", "GEMINI_MODEL", "GROQ_API_KEY")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise SystemExit("Missing settings: " + ", ".join(missing))
    rows = []
    for index, (text, when, decision, reason, stop) in enumerate(cases()):
        expected = {"when": when, "then": {"decision": decision, "reason": reason, "freeze": False},
                    "stop": stop}
        order = ("gemini", "groq") if index % 2 == 0 else ("groq", "gemini")
        for primary in order:
            if rows and interval_seconds:
                await asyncio.sleep(interval_seconds)
            start = time.monotonic()
            try:
                trees, used = await asyncio.wait_for(
                    translate_batch([{"id": "R", "text": text}], primary), 6.5)
                exact = trees["R"] == expected
            except (CompilationFailed, TimeoutError):
                used, exact = None, False
            rows.append(dict(case=index + 1, primary=primary, served_by=used, exact=exact,
                             seconds=round(time.monotonic() - start, 3)))
            print(json.dumps(rows[-1]), flush=True)
    for primary in ("gemini", "groq"):
        runs = [r for r in rows if r["primary"] == primary]
        print(json.dumps(dict(primary=primary, exact=sum(r["exact"] for r in runs), runs=len(runs),
                              fallback=sum(r["served_by"] not in (None, primary) for r in runs),
                              failed=sum(r["served_by"] is None for r in runs),
                              median_seconds=median(r["seconds"] for r in runs))))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", type=float, default=0, help="Seconds between cases and provider orders")
    args = parser.parse_args()
    if args.interval < 0:
        parser.error("--interval must be nonnegative")
    asyncio.run(main(args.interval))
