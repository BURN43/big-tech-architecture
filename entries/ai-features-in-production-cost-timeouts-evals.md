# AI features in production: cost limit, token caps, timeouts with fallback, evals, cache, output validation
- Topic: A built-in LLM feature must neither blow the budget (one tenant, one attacker) nor block the app, and its quality must stay measurable with every prompt change. Prompt injection: see `prompt-injection-in-ai-features`. | Risk: medium to high (cost, availability) | Keywords: llm, token, max_tokens, denial of wallet, unbounded consumption, budget per tenant, timeout, fallback, eval, regression test, prompt caching, output validation, 429, 529
- Sources (all read on 2026-12-26, own summary):
  1. OWASP GenAI "LLM10:2025 Unbounded Consumption", https://genai.owasp.org/llmrisk/llm102025-unbounded-consumption/
  2. Anthropic docs "Claude API errors", https://docs.anthropic.com/en/api/errors (sections on error codes, retries, request size)
  3. Anthropic docs "Prompt caching", https://docs.anthropic.com/en/docs/build-with-claude/prompt-caching (lifetime, price factors)
  4. Anthropic docs "Define success criteria and build evaluations", https://docs.anthropic.com/en/docs/test-and-evaluate/develop-tests
  Note: These are all vendor docs from one vendor (plus OWASP). Numbers and prices change, so read them again before use. I have not read an independent operational case study on LLM costs.

## Summary
- OWASP LLM10: Unbounded consumption covers "Denial of Wallet" (attackers drive up the usage-based bill with many requests) and outages caused by overload. Countermeasures on the list: limit input sizes, rate limits and user quotas, timeouts and throttling, logging with anomaly detection, controlled degradation under load, a limit on queued actions, role-based access.
- Anthropic docs: errors 429 (rate limit, also the organization's spend limit), 504/`timeout_error`, 529 (overloaded). A 429 caused by the spend limit has no `retry-after` header and only stops once access is restored, so limit your retries. Use streaming for long-running work instead of one long request. Errors can occur mid-stream after a 200 (the SDK does not retry those). The SDK waits according to `retry-after` or with a backoff of 0.5 to 8 s and retries on 408, 409, 429 and from 500 up, among others. Client code without the SDK should respect `x-should-retry` and `retry-after` itself and set a retry limit.
- Caching: The vendor can reuse identical prompt prefixes. The default lifetime is 5 minutes (refreshed on use), optionally 1 hour. Price factors according to the docs: writing for 5 min = 1.25 times, for 1 h = 2 times, reading = 0.1 times the input price (less for some models). This saves input cost for long, stable prefixes (system prompt, documents). It does not replace your own result cache for identical questions (own assessment).
- Evals: Success criteria should be specific and measurable (example from the docs: less than 0.1% of 10,000 answers flagged by the content filter). Evals should reflect real tasks and edge cases and be graded automatically where possible (exact match, code, LLM grading), with volume before individual quality. Order of grading methods: code first (fast, reliable), humans only when necessary, LLM grading only after its reliability has been checked.

## Decision / Rationale
- Every LLM call goes through your own wrapper, which enforces: a server-side `max_tokens` cap (never use the client value unchecked), input length, a daily budget per tenant/user (counter in your own database, checked before the call, exceeding it = a clear 429 instead of silent cost), a timeout (short, e.g. 10 to 30 s depending on the task; the value is my choice, unverified) with fallback text, and at most 1 to 2 retries with jitter, only for retryable errors.
- Treat output as data: validate the schema (JSON Schema/Zod/Pydantic), on failure use the fallback instead of raw text. Nothing unvalidated goes to the database, shell or HTML.
- Version your prompts. An eval set (start: 20 to 50 real cases, the number is my rule of thumb) runs in CI on every prompt or model change.
- When not to use: An internal tool with a few known users needs no tenant budget, but it still needs the organization limit at the vendor and an alert. Evals are not worth it for one-off scripts. Use your own answer cache only for requests without personal or tenant-specific differences; otherwise use a key per tenant (as in the fixture).
- Unverified: typical cost per request, sensible budgets, accuracy of LLM graders. Only your own bill knows the cost.

## Verify
**(a) Static:**

Run in the project folder (`rg` = ripgrep), each line on its own. No match means "unclear", not "ok".
```bash
# 1 All LLM call sites
rg -n -i 'openai|anthropic|@ai-sdk|langchain|ollama|generateText|messages\.create|chat\.completions' -g '*.{ts,tsx,js,py}' .
# 2 Output length set, or taken from the client body
rg -n 'max_tokens|maxTokens|max_output_tokens|maxOutputTokens' -g '*.{ts,tsx,js,py}' .
# 3 Timeout and retry limit, read next to the LLM calls
rg -n 'timeout|AbortSignal|signal:|maxRetries|max_retries' -g '*.{ts,tsx,js,py}' .
# 4 Usage is read and stored
rg -n 'usage\.|input_tokens|output_tokens|prompt_tokens|completion_tokens|totalUsage' -g '*.{ts,tsx,js,py}' .
# 5 Counter per tenant or user: files with an LLM call, then tables
rg -l --null -i 'openai|anthropic|@ai-sdk|generateText' -g '*.{ts,tsx,js,py}' . | xargs -0 -r rg -n -i 'tenant|organization|user_?id'
rg -n -i 'model \w*(usage|budget)|create table \S*(usage|budget)' -g '*.{prisma,sql}' .
# 6 Output validated
rg -n 'zod|safeParse|pydantic|jsonschema|response_format|structured' -g '*.{ts,tsx,js,py}' .
# 7 Eval set present: content, then folders
rg -l -i '\bevals?\b|golden|promptfoo|braintrust|langsmith' -g '!**/node_modules/**' .
rg --files -g '**/{eval,evals}/**' -g '!**/node_modules/**' .
# 8 Caching in files with an LLM call
rg -l --null -i 'openai|anthropic|@ai-sdk|generateText' -g '*.{ts,tsx,js,py}' . | xargs -0 -r rg -n 'cache_control|cache\.get|redis'
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| `max_tokens` capped on the server, client cannot raise it | | file:line | `Math.min(client, MAX)` |
| Input size limited (characters/tokens, file size) | | file:line | 413 when exceeded |
| Budget per tenant/user checked before the call, exceeding it → 429 | | table/counter | counter + daily limit |
| Rate limit on the AI endpoint (see `rate-limiting`) | | file:line | limit per user |
| Spend limit/alert set at the vendor | | vendor console | set a limit |
| Timeout + fallback, retries limited (no retry on a spend-limit 429) | | file:line | `AbortSignal.timeout` + fallback |
| Output validated against a schema, no raw text in database/HTML | | file:line | Zod/Pydantic |
| Eval set runs on prompt changes (CI) | | file path/workflow | 20 real cases as a test |
| Cache for identical requests, key includes the tenant | | file:line | Hash(tenant+prompt) |

**(b) Dynamic** (local, fixture LLM only, no real vendor, no cost): `python3 tests/llm-ops.py selftest` starts `tests/fixtures/llm_ops_server.py` (app on PORT, fake LLM on PORT+1) as `bad` and `good` on free ports and checks: (1) 30 requests from tenant t1 stay below 1.5 times the budget and tenant t2 can still be served, (2) `max_tokens=100000` reaches the LLM as 1000 at most, (3) 200,000 characters of input are rejected, (4) hanging LLM → answer within 3 s at most, without a 5xx, (5) broken LLM output is not passed through unchecked, (6) three identical requests = at most one LLM call. Measured 2026-12-26: bad = gap on all six points (t1 used 5340 tokens with a budget of 1000, answer after 5.0 s), good = ok. Your own test environment: `python3 tests/llm-ops.py APP_URL STUB_URL` (app: `POST /ask {tenant,prompt,max_tokens}`, `POST /admin/reset`; stub: `/mode?set=ok|slow|garbage`, `/reset`, `/stats`).
- Not checked: real vendor error codes (429/529/stream abort), token counting by the real tokenizer (the fixture estimates characters/4), prompt cache at the vendor (only your own result cache), answer quality (evals only as a checklist item, no eval run), streaming, tool calls.
- Self-assessment against QUALITY.md: 1 source read 2; 2 core idea 2 (price factors, error codes, example criterion); 3 rule + when not to use 2; 4 checks 2; 5 source diversity 0.5 (OWASP plus one vendor, prices change, no operational case study) = 8.5/10, honestly 8.
