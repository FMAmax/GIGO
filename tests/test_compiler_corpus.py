"""Run both providers on the same independent, uncached translations."""

import asyncio
import json
import os
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).parent


def load_cases():
    return json.loads((ROOT / "rules_corpus.json").read_text(encoding="utf-8"))


def canonical(value):
    if isinstance(value, dict):
        if set(value) in ({"all"}, {"any"}):
            key = next(iter(value))
            return [key, sorted((canonical(child) for child in value[key]), key=repr)]
        return sorted((key, canonical(child)) for key, child in value.items())
    if isinstance(value, list):
        return [canonical(child) for child in value]
    return json.dumps(value, ensure_ascii=False)


def test_corpus_has_two_distinct_wordings_per_tree():
    cases = load_cases()
    assert len(cases) >= 20
    assert len({case["id"] for case in cases}) == len(cases)
    texts = [text for case in cases for text in case["texts"]]
    assert all(2 <= len(case["texts"]) <= 3 for case in cases)
    assert len(set(texts)) == len(texts)
    assert len({repr(canonical(case["expected"])) for case in cases}) == len(cases)


@pytest.mark.live
@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("NW_LIVE_CORPUS") != "1", reason="set NW_LIVE_CORPUS=1 to use provider quota")
async def test_live_corpus():
    from dotenv import load_dotenv

    from app.rules.compiler import CompilationFailed, translate_batch

    load_dotenv()
    assert all(os.getenv(key) for key in ("GEMINI_API_KEY", "GEMINI_MODEL", "GROQ_API_KEY")), (
        "both provider configurations must be available for the comparison"
    )
    cases = load_cases()
    night0 = json.loads((ROOT / "nights" / "night0.json").read_text(encoding="utf-8"))
    fixtures = json.loads((ROOT / "rules_fixture.json").read_text(encoding="utf-8"))
    for index in (0, 4):
        event = night0["deliveries"][index]["event"]
        ruleset = event["config"]["rules"] if index == 0 else event["rules"]
        cases.extend({"id": f"{ruleset['version']}-{rule['id']}", "texts": [rule["text"]],
                      "expected": fixtures[rule["text"]]} for rule in ruleset["rules"])
    failures = []
    pause = float(os.getenv("NW_CORPUS_INTERVAL", "2"))
    for case in cases:
        for wording, text in enumerate(case["texts"], 1):
            for primary in ("groq", "gemini"):
                start = time.monotonic()
                try:
                    translated, served_by = await asyncio.wait_for(
                        translate_batch([{"id": "R", "text": text}], primary), timeout=6.5,
                    )
                    actual = translated["R"]
                except (CompilationFailed, TimeoutError):
                    actual, served_by = None, None
                elapsed = time.monotonic() - start
                exact = canonical(actual) == canonical(case["expected"])
                evidence = (f"{case['id']}/{wording} primary={primary} served_by={served_by} "
                            f"exact={exact} seconds={elapsed:.2f}")
                print(evidence)
                if not exact or served_by != primary or elapsed >= 4:
                    failures.append(f"{evidence}\n{text}\nexpected={case['expected']!r}\nactual={actual!r}")
                await asyncio.sleep(pause)
    assert not failures, "\n\n".join(failures)
