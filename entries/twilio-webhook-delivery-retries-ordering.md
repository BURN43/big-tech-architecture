# Twilio: webhook delivery, retries, idempotency token, ordering of status callbacks
- Topic: A provider calls your own server by webhook (message delivered, call ended). The receiver must acknowledge quickly, tolerate retries and duplicate delivery, and must not rely on ordering. Forgery protection: see `payment-webhook-forgery`. | Risk: high (double effect, wrong final state) | Keywords: twilio, webhook, status callback, retry, idempotency token, ordering, out-of-order, timeout, dedup, sms
- Sources (1 to 3 read 2026-12-26, 4 and 5 read 2026-12-27; docs and specification, no engineering retrospective; own summary):
  1. Twilio docs "Webhook connection overrides" (legacy section; retry policy, timeouts), https://www.twilio.com/docs/usage/webhooks/webhooks-connection-overrides
  2. Twilio docs "Track outbound message status" (warning about ordering), https://www.twilio.com/docs/messaging/guides/track-outbound-message-status
  3. Twilio docs "Webhooks FAQ" and "Webhooks security", https://www.twilio.com/docs/usage/webhooks/webhooks-faq and https://www.twilio.com/docs/usage/webhooks/webhooks-security
  4. Standard Webhooks, specification (open standard, cross-provider), https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md
  5. Stripe docs "Webhooks", https://docs.stripe.com/webhooks
  Gap: I did not find/read an engineering or postmortem source on Twilio's delivery system (the postmortem URL returned 404).

## Summary
- Mechanics: On events, Twilio sends an HTTP POST/GET to the configured URL. The delivery parameters are adjustable (an older method according to the docs, the newer one uses the webhooks configuration API): connect timeout 100 to 10000 ms (default 5000), read timeout 100 to 15000 ms (default 15000), total time at most 15000 ms, retries 0 to 5 (default 1), retry rules `4xx`, `5xx`, `ct` (connection/TLS), `rt` (read timeout), `all` (default: only `ct`). Partial responses are not retried.
- Consequence of the defaults (my conclusion): By default, only connection errors are retried; if you set `rt`, `5xx` or `all`, you get duplicate deliveries on slow responses, although the first call may still be running on the server.
- To tell retries apart, the docs name the header `I-Twilio-Idempotency-Token`.
- Calls: a hard limit of 15 s for all call-related HTTP requests, which overrules other overrides.
- Ordering: Status callbacks are HTTP requests with varying latency, and some status changes follow each other quickly; there is explicitly no guarantee that they arrive in the order sent. A handler must expect this.
- Signature: verify `X-Twilio-Signature` before responding; Twilio occasionally adds new parameters without notice, and the integration must tolerate unknown fields.
- Acknowledgement: Events without interaction only need `200 OK`.
- Other providers confirm the pattern (sources 4 and 5): Stripe also guarantees no ordering, advises against deriving it from `created`, warns about duplicates and wants a fast 2xx before any longer logic. The standard requires a `webhook-id` that stays the same across all retries.
- Difference: How often delivery is retried depends heavily on the provider. Twilio by default 1 retry, only on connection errors, at most 15 s; Stripe up to three days with growing intervals (live mode); the standard recommends several days with backoff and jitter and a 15 to 30 s timeout. So with Twilio, an outage of your own lasting minutes can cost events, while Stripe delivers them later (my conclusion).

## Decision / rationale
- Webhook handler = acknowledge first: verify the signature, write the event (token, SID, status) to a queue/table, answer 200 immediately, do the work asynchronously (see `saga-and-outbox`, `idempotency`). This keeps the handler below every timeout, and a retry is harmless.
- Deduplicate double delivery by token or (SID, status); side effects (notify the customer, bill) only after a successful insert.
- Actively catch up on missed events (reconcile status through the API) if the provider, like Twilio, hardly retries. Choose a retention time for tokens that is longer than the provider's retry window (own conclusion).
- Only move the status forward: define a ranking (queued < sending < sent < delivered/undelivered/failed); an older status that arrives later overwrites nothing.
- Ignore unknown fields; do not force parameters into a strict structure.
- When not to use: If retries are off or left at the default (connection errors only) and the effect is idempotent by nature (set a status, no money/no email), a ranking without a token table is enough. A hard ordering guarantee would need queries to the API instead of callbacks alone (the exact API solution was not read here).
- Unverified: how often Twilio delivers twice in practice, the internal delivery architecture, behavior when configured through the new webhooks API (not read).

## Verify
**(a) Static:**

Run in the project folder (`rg` = ripgrep), each line separately. No match means "unclear", not "ok".
```bash
# 1 Handler and signature check
rg -n 'StatusCallback|MessageStatus|MessageSid|X-Twilio-Signature|validateRequest|RequestValidator' -g '*.{ts,tsx,js,py}' .
# 2 Token used
rg -n -i 'I-Twilio-Idempotency-Token|webhook-id|idempotency' -g '*.{ts,tsx,js,py}' .
# 3 Work before the acknowledgement: read the order of matches per handler file
rg -l --null 'MessageStatus|StatusCallback' -g '*.{ts,tsx,js,py}' . | xargs -0 -r rg -n 'await .*(send|charge|update|create)|status\(200\)|sendStatus|return'
# 4 Status overwritten blindly, or ranking comparison present
rg -n -i 'MessageStatus.*(=|set|update)' -g '*.{ts,tsx,js,py}' .
# 5 Strict parsers reject new fields
rg -n 'z\.object\(.*strict|\.strict\(\)|strictObject|additionalProperties: false|extra *= *["\x27]forbid' -g '*.{ts,tsx,js,py}' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Signature verified (with the URL without the fragment, see docs) | | file:line | `RequestValidator` |
| Acknowledgement in under 1 to 2 s, work asynchronous | | file:line | queue + immediate 200 |
| Deduplication by token or (SID, status) with a unique index | | Schema | unique constraint |
| Status transitions only forward | | file:line | ranking table |
| Unknown fields do not lead to 4xx/5xx | | Parser | `passthrough`/`ignore extra` |
| Retry rule in the Twilio configuration known (only `ct` or more?) | | Console/URL fragment | set it deliberately |
| Failed processing ends up in dead letter/retry, alert | | Queue configuration | DLQ |

**(b) Dynamic** (local): `python3 tests/webhook-delivery.py selftest` starts `tests/fixtures/webhook_receiver_server.py` as `bad` and `good` on free ports. The script plays the sender: 1 s read timeout, retry with the same token, status `sent` after `delivered`, extra field. Measured 2026-12-26: bad = gap in all four points (acknowledgement too late after 1.5 s, side effect 2 times, final state `sent` instead of `delivered`, 500 on an extra field), good = ok. Your own test environment: `python3 tests/webhook-delivery.py URL` (expects `POST /status`, `GET /state?sid=`, `POST /reset`).
- Not verified: real Twilio delivery (only a local replica of the sender, the timeout retry simulates `rp=rt` and is not Twilio's default behavior), signature check (covered in `webhook-forgery.sh`), queue resumption after a crash, voice webhooks with TwiML.
- Self-assessment QUALITY.md: 1 source read 2; 2 core idea with numbers from the docs 2; 3 rule + when not to use 2; 4 checks 2; 5 source diversity 1.5 (Twilio, Stripe and a cross-provider standard, but no operational retrospective) = 9.5/10, honestly 8.5 to 9.
