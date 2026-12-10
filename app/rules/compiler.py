"""Compile a ruleset with two independent providers and one shared deadline."""
import asyncio
import json
import os
from pathlib import Path
from urllib.parse import quote

import httpx

from app import diag
from app.rules.validate_tree import parse_batch

SPEC = Path(__file__).with_name("rule_language.txt").read_text(encoding="utf-8")
GROQ_SPEC = Path(__file__).with_name("groq_rule_language.txt").read_text(encoding="utf-8")
FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "rules_fixture.json"
CACHE = {}


class CompilationFailed(Exception):
    pass


async def generate(client, provider, prompt):
    if provider == "gemini":
        model = quote(os.environ["GEMINI_MODEL"], safe="")
        response = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
            json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {
                "temperature": 0, "responseMimeType": "application/json"}},
        )
        response.raise_for_status()
        parts = response.json()["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))
    response = await client.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"]},
        json={"model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"), "temperature": 0,
              "messages": [{"role": "user", "content": prompt}],
              "response_format": {"type": "json_object"}},
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


async def translate_batch(batch, primary):
    if primary not in {"gemini", "groq"}:
        raise CompilationFailed("NW_PRIMARY must be gemini or groq")
    fallback = "groq" if primary == "gemini" else "gemini"
    instructions = ('\nTranslate the supplied texts only. Output JSON {"rules":[{"id":...,'
              '"when":...,"then":{"decision":...,"reason":...,"freeze":false},"stop":false}]}. '
              'The expected top level is an object with a rules array. Each array entry is an object, never an encoded string. Keep input IDs. Use unknown.<snake_name> for undefined facts. Rules:\n'
              + json.dumps(batch, ensure_ascii=False))
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 6.45
    async with httpx.AsyncClient() as client:
        for provider, role in [(primary, "primary"), (fallback, "fallback")]:
            component = f"{provider}_{role}"
            budget = deadline - loop.time()
            if role == "primary":
                budget = min(3.6, budget)
            try:
                spec = GROQ_SPEC if provider == "groq" else SPEC
                raw = await asyncio.wait_for(generate(client, provider, spec + instructions), budget)
                trees = parse_batch(json.loads(raw), [r["id"] for r in batch])
            except (TimeoutError, httpx.TimeoutException):
                diag.record(component, "timeout")
            except httpx.HTTPStatusError as exc:
                diag.record(component, "error", str(exc.response.status_code))
            except (httpx.RequestError, KeyError, TypeError, IndexError, ValueError, AttributeError) as exc:
                diag.record(component, "error", type(exc).__name__)
            else:
                diag.record(component, "ok")
                return trees, provider
    raise CompilationFailed("both providers failed")


async def compile_ruleset(ruleset):
    if os.getenv("NW_COMPILER") == "fixture":
        translations = json.loads(FIXTURE.read_text(encoding="utf-8"))
    else:
        primary = os.getenv("NW_PRIMARY", "gemini")
        translations = CACHE.setdefault(primary, {})
        missing = {r["text"]: r["id"] for r in ruleset["rules"] if r["text"] not in translations}
        if missing:
            batch = [{"id": key, "text": text} for text, key in missing.items()]
            try:
                trees, _ = await asyncio.wait_for(translate_batch(batch, primary), 6.5)
            except (TimeoutError, CompilationFailed) as exc:
                diag.record("compile", "error", type(exc).__name__)
                raise CompilationFailed("could not compile ruleset") from exc
            translations.update({text: trees[key] for text, key in missing.items()})
    try:
        rules = [{**{k: r[k] for k in ("id", "enabled", "priority")}, **translations[r["text"]]}
                 for r in ruleset["rules"]]
    except KeyError as exc:
        raise CompilationFailed("missing fixture rule") from exc
    diag.record("compile", "ok")
    return {**ruleset, "rules": rules}
