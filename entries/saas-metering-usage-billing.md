# Counting and billing usage (metering): idempotency, pipeline, correction
- Topic: Metering / usage-based billing. Risk: high (money). Keywords: usage, meter event, transaction_id, dedup, late events, billing period, invoice, aggregation, correction.
- Sources (read 2026-12-26; both are product docs, not an engineering blog about internals):
  - Stripe docs, "Record usage for billing with the API", https://docs.stripe.com/billing/subscriptions/usage-based/recording-usage-api (page date not given)
  - Lago docs, "Ingesting usage" (section Idempotency and deduplication), https://getlago.com/docs/guide/events/ingesting-usage (page date not given; the sections "Late-arriving/Correcting events" were collapsed and were NOT read)
- Problem: Usage (API calls, tokens, seats) is counted twice, too late or wrongly and ends up on the invoice.
- Summary:
  - Stripe: Usage arrives as an event with a name, customer, numeric value and an optional timestamp. Every event has an identifier that you can set yourself (otherwise one is generated), and it prevents double counting together with idempotency keys. Processing is asynchronous: totals and invoice previews are not up to date immediately.
  - Stripe time window: timestamps at most 35 days old and at most 5 minutes in the future. Accepted does not mean billed: events that arrive after the invoice is finalized can be missing from the invoice.
  - Stripe limits: 1000 calls/s per account, only one concurrent call per customer and meter, cardinality limits for dimensions (10,000 combinations/hour and meter, 100 per customer). Beyond that: pre-aggregate or use the high-throughput path.
  - Lago: Dedup via `transaction_id`, also across delivery paths. Depending on the store, a duplicate is rejected (422) or replaced. With the ClickHouse store, the `timestamp` is part of the key: same ID, different timestamp = new event, billed twice. If you send no timestamp, Lago sets the arrival time, so every retry would be a new event.
  - Lago's advice: derive IDs deterministically from source data, set timestamps yourself, resend the original message unchanged on retry. Compare the invoice with your own count per billing period.
- Decision: Events are the source of truth, invoices are calculated from events. Stable identifiers make retries harmless.
- Rule: Every usage event gets an ID derived from the operation (not random per attempt) and a fixed timestamp. Corrections are separate events with a reason, not an overwrite of the total. Document the time window and closing time.
- When not to use: Flat prices with no link to quantity. With few events, a table with a UNIQUE ID is enough; an event pipeline only pays off at high volume.

## Verify
(a) Static:
```
# 1 Where usage is recorded
rg -n -i 'usage|meter|metering|billable|quota_used|tokens_used' -g '!**/node_modules/**' -g '!*.lock' .
# 2 Unique event ID present
rg -n -i 'meter_events|meterEvent|transaction_id|idempotency.?key|event_id' -g '!**/node_modules/**' .
# 3 Counter incremented instead of storing an event
rg -n -i 'usage\s*(\+=|=\s*usage\s*\+)|increment.*usage|usage.*increment|UPDATE .*usage\s*=\s*usage' -g '!**/node_modules/**' .
# 4 Prisma: usage model with uniqueness, also across several lines; no match here is a gap
rg -n -U -i 'model \w*(usage|meter)\w* \{[^}]*@unique[^}]*\}' -g '*.prisma' .
# 5 Python
rg -n -i 'meter|usage_record|billing' -g '*.py' .
# 6 Timestamp only set when sending
rg -n 'Date\.now\(\)|new Date\(\)|time\.time\(\)' -g '*usage*' -g '*meter*' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Does every usage event have a unique ID derived from the operation (UNIQUE)? | | | ID = hash of (customer, operation, time), UNIQUE constraint |
| Is the timestamp set once at creation and sent unchanged on retry? | | | Store the timestamp in the event, do not reset it when sending |
| Is usage stored as an event (not just a counter increment)? | | | Add an event table, derive the counter from it |
| Correction as a new event with a reason (no overwriting)? | | | Type `correction` + `reason` |
| Closing time per billing period and handling of late arrivals defined? | | | Document the window, move late arrivals to the next period or issue a credit note |
| Invoice reconciled with your own count (sample/job)? | | | Monthly comparison |
| Invalid quantities (negative, text, huge) rejected? | | | Validation at the entry point |

(b) Dynamic (local fixture server):
```
python3 tests/fixtures/metering_server.py bad 19421 &  python3 tests/saas-metering.py http://127.0.0.1:19421   # RESULT: gap
python3 tests/fixtures/metering_server.py good 19422 & python3 tests/saas-metering.py http://127.0.0.1:19422   # RESULT: ok
```
Test: deliver the same event three times (the total must stay 25), a negative/text quantity, a correction must keep the history. Against your own system only with matching endpoints (`POST /events`, `GET /usage?customer=`); otherwise move the test logic into your own integration test.
Not verified: ordering/delay in asynchronous pipelines, cardinality limits, time zones, races at invoice finalization.

Self-assessment: source 2, core idea 2, rule/when not to use 2, checks 2, diversity 0 (two independent vendors, but both product docs, no field report, gaps in the late/correction section) = 8/10.
