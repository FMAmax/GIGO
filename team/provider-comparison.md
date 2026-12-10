# Member 2 report — Gemini and Groq fallback test

10 December 2026 · Night Watch · For Members 1 and 3

**Recommendation.** Use Groq `openai/gpt-oss-20b` as primary and Gemini `gemini-3.5-flash-lite` as fallback. Groq-first compiled all three test rules exactly on the first attempt and had the lower median end-to-end latency.

| Provider order | Exact matches | Fallback used | Median latency |
| --- | ---: | ---: | ---: |
| Groq → Gemini | 3/3 | 0/3 | 1.17 s |
| Gemini → Groq | 2/3 | 1/3 | 2.26 s |

## What we tested

The local runner called the live provider APIs with the same three uncached rules in both orders, with 30 seconds between benchmark requests. A pass required an exact match on the condition, decision, reason, freeze flag, and stop flag. The Groq rule reference was shortened by 88%. Gemini 3.8 Flash returned HTTP 503 during the readiness check, so the comparison used Gemini 3.5 Flash-Lite after it answered successfully.

| Rule | Groq first | Gemini first |
| --- | --- | --- |
| Amount of at least 7000 Taka | Exact, 1.43 s | Exact via Groq fallback, 3.21 s |
| Case-insensitive memo match with English and Bangla text | Exact, 1.17 s | Incorrect tree from Gemini, 2.26 s |
| New payee | Exact, 1.14 s | Exact, 1.97 s |

Gemini’s memo result passed structural validation, so fallback never ran. This is why the comparison measures exact trees as well as successful API calls. All eight existing repository tests also passed.

## Handoff

- **Member 1.** After merge, configure Render with `NW_PRIMARY=groq`, `GROQ_MODEL=openai/gpt-oss-20b`, `GEMINI_MODEL=gemini-3.5-flash-lite`, and both provider keys in the service environment. [Implementation tested](https://github.com/FMAmax/GIGO/commit/9b92086)
- **Member 3.** Repeat the comparison on Night 0 and the paraphrase corpus, including nested conditions, negation, and multilingual memos. Then exercise Groq → Gemini recovery on Render and confirm the responding provider in `/version`. All three Groq primary calls succeeded in this sample, so that live fallback path still needs verification.

To reproduce the three-case comparison with the models above and both keys available, run this from the repository root:

```sh
.venv/bin/python -m scripts.compare_providers --interval 30
```
