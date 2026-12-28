# Switching AI models: pinned versions, retirement dates, eval gate, shadow, canary, rollback
- Topic: Model migration in products that call a hosted language model. Risk: medium (outage on the retirement date, silent loss of quality, wrong costs). Keywords: model id, snapshot, alias, latest, deprecation, retirement, shutdown_date, eval gate, shadow, canary, rollback, tokenizer, prompt version, fallback.
- Sources (all read 2026-12-28; the vendor pages change often, read them again before a switch):
  - Anthropic, "Model deprecations", https://platform.claude.com/docs/en/about-claude/model-deprecations and "Model IDs and versioning", https://platform.claude.com/docs/en/about-claude/models/model-ids-and-versions
  - Anthropic, migration guide for Claude Opus 5.6, https://platform.claude.com/docs/en/models/opus-5-6/migration-guide (read in parts: request rules, tokenizer, list of changes)
  - OpenAI, "Deprecations", https://developers.openai.com/api/docs/deprecations
  - Google, "Gemini deprecations", https://ai.google.dev/gemini-api/docs/deprecations
  - Chen, Zaharia, Zou, "How is ChatGPT's behavior changing over time?" (2023), https://arxiv.org/abs/2307.09009
  - Field report as a paper: migration of a commercial question-answering system away from Claude 3 Haiku (2026), https://arxiv.org/abs/2604.27082
- Problem: A model is an outside dependency with an end date. If the ID floats, behavior changes without a deploy. If the ID is pinned, it stops working one day. A swap of the ID alone can fail outright or quietly give worse answers.
- Summary (core idea):
  - **Notice periods differ.** Anthropic gives at least 60 days for publicly released models. OpenAI gives at least 6 months for generally available models, 3 months for specialized variants, and possibly only 2 weeks for previews. Cloud platforms that resell a model can have their own dates.
  - **"Retired" does not always mean an error.** Anthropic answers with 404 `not_found_error`. Google routed `gemini-4-argon` requests from existing projects to `gemini-4-carbon` from 2026-12-15. Own conclusion: compare the model named in the response with the one you asked for, otherwise you miss a reroute.
  - **An ID without a date is not always an alias.** At Anthropic, dateless IDs are fixed snapshots from the 4.6 generation on; before that, the short form points to the newest dated snapshot. Guessing from the shape of the name is unreliable. Keep a list with the retirement date of every ID.
  - **The same service can drift.** In the 2023 study, over 50% of GPT-4's code answers ran directly in March and only 10% in June. One cause: the later version added markdown code fences. Even with fixed weights, Anthropic says that changes to the serving infrastructure can cause minor differences.
  - **A new ID can need a new request.** Claude Opus 5.6 returns 400 for sampling parameters and thinking budgets that some older models accepted. Compared with some older models, the same text can take up to about 35 percent more tokens. Limits, truncation and cost estimates must be measured again.
  - **Compare per dimension.** The field report first drops models that break the output format, then compares correctness, "I don't know" rate, response time and style with the old model. One candidate was dropped for slower answers, and a reasoning variant because bad style rose from 2.1% to 7.5%. The automatic metrics were first checked against human judgment.
  - **Prompt tuning is not a sure gain.** In that report, manual and automatic prompt changes showed no statistically significant improvement over the old prompt. So test the old prompt on the new model first.
- Decision: Treat model ID, prompt, request settings and token limits as one versioned release. Order: baseline, gate, shadow, canary, full switch, with the old release ready until it retires.
- Rule:
  1. If a model ID is in production, then pin it and keep its retirement date in a registry file. CI warns 60 days ahead (own value: the shortest regular notice above). Previews need a shorter check interval.
  2. If a retirement is announced, then save outputs, latency and cost of the old model now. After shutdown the baseline can no longer be produced.
  3. If the candidate is worse in **any** important case group, then do not switch, even if the average is better. Example from the test: FAQ 90 to 100%, refunds 95 to 88%. The average rises, refunds break. The allowed drop (2 points in the fixture) is your own business decision and must be larger than the noise of your eval set.
  4. If the change touches live users, then run shadow traffic first (no tools, no writes, errors stay invisible), then a small canary assigned per user or tenant, not per request.
  5. If the vendor says "model not found", then do not retry the same ID. Switch to a fallback that has passed the same gate, and raise an alarm. OpenAI notes that this error alone does not prove retirement; missing access is another cause.
  6. If you roll back, then switch model **and** prompt back together. Rollback works only until the old model retires. After that, the tested fallback is your only way back.
- When not to use: Prototypes and internal tools without users: a pinned ID and a calendar entry are enough. Shadow traffic doubles model cost and sends user data once more, so skip it for low volume or if the new vendor is not yet approved. Do not wait for a perfect gate when the shutdown is days away: use the smallest set of critical cases and a reversible switch.
- Related: [ai-features-in-production-cost-timeouts-evals](ai-features-in-production-cost-timeouts-evals.md) (building the eval set, cost limits), [feature-flags-and-canary-release](feature-flags-and-canary-release.md), [prompt-injection-in-ai-features](prompt-injection-in-ai-features.md) (repeat attack cases for every new model), [privacy-gdpr-cookies-consent](privacy-gdpr-cookies-consent.md) (new vendor = new processor).

## Verify
(a) Static (a search without a hit is `unclear`, not `ok`):
```
# 1 Floating model names; every hit is a gap in production code
rg -n -i '(claude|gpt|gemini|mistral|codestral|llama|deepseek|grok|qwen)[a-z0-9.:@-]*[-:@](latest|stable|default)\b' -g '!**/node_modules/**' .
# 2 Where is the model chosen? More than one place = risk of a half switch
rg -n -i '(model|model_?(id|name)|deployment(_?name)?)["'\'']?\s*[:=]\s*["'\''`]|\b(openai|anthropic|google|mistral|bedrock|azure)\(\s*["'\''`]' -g '!**/node_modules/**' .
# 3 Is the served model read from the response?
rg -n -i '(response|resp|res|completion|result|message|msg|data)\.(model|model_?version)\b|\[["'\'']model(Version)?["'\'']\]' -g '!**/node_modules/**' .
# 4 Settings that a new model may reject
rg -n -i '\b(temperature|top_?p|top_?k|budget_?tokens)\b["'\'']?\s*[:=]' -g '!**/node_modules/**' .
# 5 Token counts tied to one tokenizer or to a rule of thumb
rg -n -i 'tiktoken|encoding_for_model|encodingForModel|count_?tokens|\.length\s*/\s*(3|4)\b|len\([^)]*\)\s*//?\s*(3|4)\b' -g '!**/node_modules/**' .
# 6 Is "model not found" handled at all?
rg -n -i 'model_not_found|not_found_error|NotFoundError|ModelNotFound' -g '!**/node_modules/**' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Every production model ID pinned, no floating name? | | | Write out the ID, one config place |
| Retirement date known for every ID, CI warns ahead? | | | `models.json` plus the scan below in CI |
| Served model, prompt version and token usage logged per call? | | | Three fields in the call log, alarm on mismatch |
| Gate compares old and new per case group, same cases, same grader? | | | Report per group, block on the worst group |
| Is the automatic grader checked against human labels? | | | Label 50 answers by hand (own value), measure agreement |
| Shadow run without tools, writes or user-visible errors? | | | Switch tools off, catch errors, separate budget |
| Canary fixed per user or tenant? | | | Hash of the ID instead of a random number |
| Token limits and cost measured with the new model? | | | Use the vendor's token count, add headroom |
| Fallback model has passed the gate and was tried this quarter? | | | Block the main model in staging once |
| Rollback restores model and prompt together, without a deploy? | | | One release record with both |

(b) Dynamic. The scan reads **your own project** (no network). You maintain the dates in `models.json`:
```
[{"id": "vendor-model-20260901", "retires": "2027-09-01"}, {"id": "other-model", "retires": null}]

python3 tests/ai-model-migration.py scan path/to/project --registry=models.json --days=60
```
Exit 1: floating name, past its date, or retiring within 60 days. Exit 2: ID not in the registry, or no ID found. `null` means "looked up, no date announced". The scan knows common vendor names; an in-house name is found once it is in the registry.

App test against the bundled example (invented models, no vendor call):
```
python3 tests/fixtures/model_migration_server.py bad 19701 &   python3 tests/ai-model-migration.py http://127.0.0.1:19701   # RESULT: gap
python3 tests/fixtures/model_migration_server.py good 19702 &  python3 tests/ai-model-migration.py http://127.0.0.1:19702   # RESULT: ok
python3 tests/ai-model-migration.py selftest
```
It covers: pinned ID, log fields, retired model, silent reroute, gate per case group, shadow without a second mail, failing shadow, canary share and stickiness, rejected settings, token budget, rollback of model and prompt. For your own app, offer the same routes in a test setup with a fake vendor, or copy the checks into your integration test.

Not verified: real vendor behavior on the retirement date (no paid calls), quality of real models, how large your eval set must be, special rules of cloud resellers, streaming and batch jobs. Dates in the summary are the state of the reading day.

Score according to QUALITY.md from an independent review (2026-12-28): 9/10. Source 2, core idea 2, rule/when not to use 2, checks 1.5 (the rollout checks need the routes of the fixture), variety 1.5 (vendor docs, two papers).
