# Email: deliverability (SPF/DKIM/DMARC), bounces, unsubscribe, sending through a queue
- Topic: Sending a SaaS's transactional and marketing mail reliably and without damage to its reputation. Risk: medium to high (reputation, duplicate sending, legal issues). Keywords: spf, dkim, dmarc, bounce, complaint, suppression, list-unsubscribe, one-click, ses, postmark, sendgrid, nodemailer, queue, idempotency, spam-rate
- Sources (read on 2026-12-26, only the pages named):
  1. Google "Email sender guidelines", https://support.google.com/a/answer/81126
  2. AWS "Amazon SES: email deliverability concepts", https://docs.aws.amazon.com/ses/latest/dg/send-email-concepts-deliverability.html
  3. Own classification of the queue part: the `idempotency` pattern (Stripe) in this repo; no mail-specific source read.
- Summary (own words):
  - Google: Anyone sending more than 5,000 mails per day to Gmail (bulk) needs SPF, DKIM and DMARC; all senders need at least SPF or DKIM. DMARC requires SPF or DKIM to match the domain in the From field. DKIM keys at least 1024 bits, 2048 recommended. All services sending for the domain (including third parties) belong in the SPF record.
  - Keep the spam rate in Google Postmaster Tools below 0.10%, never reach 0.30% or more. Google does not measure open rates; low open rates are no evidence of spam problems.
  - Marketing/subscription mail from 5,000 per day needs one-click unsubscribe: header `List-Unsubscribe` (URL) plus `List-Unsubscribe-Post: List-Unsubscribe=One-Click` (RFC 8058, RFC 2369). Additionally unsubscribing people after several bounces is allowed but does not replace one-click.
  - SES: A hard bounce (e.g. the mailbox does not exist) is permanent; SES does not retry, and AWS strongly advises against writing to the address again. A soft bounce (mailbox full, throttling) is retried several times by SES. Only hard bounces count towards the bounce rate. Complaints (spam button) come back through feedback loops. A global SES suppression list treats addresses with a recent hard bounce (at any customer) as a hard bounce itself, for up to 14 days; such cases still count towards quota and bounce rate. Further suppression lists are only linked, not read (unverified). Many bounces/complaints endanger the account; use the mailbox simulator for tests (it does not count towards the metrics).
- Decision/rationale: Deliverability is a reputation game: authentication correct, list clean (block bounces/complaints immediately), unsubscribing easy. Sending goes through a queue with an idempotency key per message (e.g. `<event>-<recipient>`), so that retries after a timeout do not send twice.
- Decision rule: Own domain: SPF + DKIM (2048) + DMARC (first `p=none` with `rua`, after evaluation `quarantine`/`reject`). Provider webhook: hard bounce and complaint -> put the address on your own block list immediately and check it before EVERY send; only count soft bounces. Marketing: one-click header and unsubscribe link. Queue: idempotency key + backoff; build the provider limits (daily quota, sends per second) into the worker as throttling. Concrete numbers for this: unverified, only visible in the provider account.
- When not to use: Below the bulk threshold one-click is not mandatory (Google), but still sensible and required in many jurisdictions (legal situation not checked, unverified). Transactional mails (password reset) need no unsubscribe, but must not be mixed with advertising. The ten-lookup limit of SPF (RFC 7208) and DMARC details are not covered in the sources read.

## Verify
- Static (project: TypeScript/Node, Prisma, Next.js, Python):
  - `rg -n "nodemailer|sendgrid|postmark|resend|ses\.|SendEmail|smtplib|send_mail|mailgun" -g "*.{ts,tsx,js,py}" .`: places that send mail; does sending run in the request or in a queue (`bull|bullmq|celery|rq|sqs`)?
  - `rg -n "bounce|complaint|suppress|unsubscribe|List-Unsubscribe|SNS|webhook" -g "*.{ts,js,py}" .`: is there a bounce/complaint handler and a block list that is read before sending?
  - `rg -n "idempotenc|messageId|dedupe|jobId" .`: idempotency key in the send job?
  - `rg -n "model .*(Suppress|Unsubscribe|EmailEvent)|emailVerified" -g "*.prisma" .`: data model for the block list?
  - DNS (only your OWN domain): `python3 tests/mail-dns.py live DOMAIN SELECTOR` (uses `dig`).
- Result table (fill in, "ok" without evidence = only read):

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| SPF contains all sending services, one record, `-all`/`~all` | | `mail-dns.py` | merge the records |
| DKIM active, key at least 1024, better 2048 | | `mail-dns.py` | generate a new key at the provider |
| DMARC present, `rua` set, plan towards `quarantine`/`reject` | | `mail-dns.py` | `v=DMARC1; p=none; rua=mailto:...` as a start |
| Bounce/complaint webhook processed, signature checked | | file:line | endpoint + block list |
| Block list checked before every send (upper/lower case normalized) | | file:line | check in the send worker |
| Soft bounce not blocked immediately | | file:line | counter with a threshold |
| Marketing mails with List-Unsubscribe + one-click POST | | header in the sending code | add the header, build a POST endpoint |
| Sending through a queue with an idempotency key | | file:line | key per event+recipient |
| Provider limits as throttling in the worker | | config | rate limiter in the worker |
| Spam rate watched (Postmaster Tools) | | account | verify the domain there |

- Dynamic (local):
  - `python3 tests/email-bounce.py selftest`: starts `tests/fixtures/mail_server.py` (bad/good, never really sends) and checks a duplicate idempotency key, hard bounce, complaint (including upper/lower case), soft bounce (must not block), unsubscribe header. bad reports 4 gaps, good none. Your own test server with the same contract: `python3 tests/email-bounce.py URL`.
  - `python3 tests/mail-dns.py selftest`: checks stored INVENTED sample records (`tests/fixtures/mail_dns_good.txt`/`_bad.txt`; the DKIM value is a placeholder, not a real key). For files: `python3 tests/mail-dns.py file RECORDS.txt DOMAIN SELECTOR`; live only for your own domain: `python3 tests/mail-dns.py live DOMAIN SELECTOR`. The live path was NOT run against real DNS here.
  - Output in each case `RESULT: ok` or `RESULT: gap`.
- Not checked: real delivery/spam folder, signature verification of real SNS/webhook messages, SPF lookup limit (only as a heuristic in the script, RFC knowledge), DKIM key length only estimated from the Base64 length, provider limits, legal situation (GDPR/CAN-SPAM), bounce format of real providers.
- Self-assessment QUALITY.md: 1 source read 2; 2 core idea with numbers 2 (5,000/day, 0.10%/0.30%, 1024/2048); 3 rule + when not to use 2; 4 checks 2; 5 source diversity 1 (Google + AWS, both vendor docs, queue part without its own source) = 9/10, honestly more like 8.
