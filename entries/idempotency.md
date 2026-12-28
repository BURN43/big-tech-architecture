# Preventing duplicate execution (idempotency)
- Sources:
  1. Stripe, "Designing robust and predictable APIs with idempotency" (Brandur Leach, 2017-02-22), https://stripe.com/blog/idempotency, read on 2026-12-26
  2. Amazon Builders' Library, "Timeouts, retries, and backoff with jitter" (Marc Brooker, 2019-12-05), https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/, read on 2026-12-26 (part about retries)
  3. Apache Kafka 4.1, "Design", section Message Delivery Semantics, https://kafka.apache.org/41/design/design/, read on 2026-12-28
  4. PostgreSQL docs, "Unique Indexes", https://www.postgresql.org/docs/current/indexes-unique.html, read on 2026-12-28
- Problem: Networks fail. When the outcome is unclear, the client does not know whether retrying is safe (example: a double charge).
- Core idea: The client generates a unique ID (idempotency key) per action and sends it with every attempt. The server links the ID to the state of the request and applies the effect only once. PUT/DELETE are idempotent by nature. Clients retry with exponential backoff plus a random part (jitter), so that no "thundering herd" arises.
- The same problem on the consumer side (Kafka docs): if it crashes after the work but before saving the position, the same message arrives again. Simplest protection: store the position or event ID **together with the result**.
- Retries arriving at the same time: looking first and then writing is not enough. The key needs a unique constraint; the second request waits or gets 409 (own conclusion).
- Rule: Every action that moves money or has a side effect (payment, mail, booking) gets a key. Use a database transaction, so that an aborted attempt is rolled back cleanly.
- When not to use: Pure read requests and updates that are idempotent by nature.
- Check in your own code:
  1. Is there an `Idempotency-Key` header or parameter on payment and donation endpoints? (`rg -ni "idempotenc" -g "!*.md" .`)
  2. Is the key stored with the result, and does a second call return the same response? Does the key column have a unique constraint? (`rg -n -i 'idempotenc.*unique|unique.*idempotenc|@@unique' .`) Can any column of that constraint be NULL? By default PostgreSQL treats NULLs as different, so a unique index on (key, email) does not stop two rows with the same key and no email. Fix: unique on the key alone, `NULLS NOT DISTINCT`, or a lock plus a second look inside the transaction. Check every path that creates the record (public, admin, import).
  3. Is the key passed through to the payment provider (e.g. Stripe client)?
  4. Retry loops: backoff + jitter, same key on every attempt?
  5. Webhooks: is the event ID stored, so that an event delivered twice is not booked twice?

## Verify (pilot, tested against tests/fixtures/server.py)
- Static: `rg -ni "idempotenc" -g "!*.md" .` (checks 1, 3); read how the key is stored and the retry loops (checks 2, 4, 5).
- Dynamic (local test server only): `tests/idempotency.sh <order-url>`: the same key twice must return the same response, a different key a different one. Without a 2xx or without content the test reports `unclear`. If the response contains a timestamp, it only compares the ID; if the ID has an unusual name, put `FIELD=name` in front. Then it sends five simultaneous calls with a new key: all successes must carry the same ID, 409 or 425 is fine. It creates three test records, more if there is a gap. It can miss a very short race, so look up the unique constraint in the code. It compares responses and does not count records.
- Done when every check is reported as ok / gap / unclear with file:line or a measured value.
