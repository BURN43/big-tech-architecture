# Booking money and credit in a ledger (double entry, immutable, reconciled)
- Topic: Ledger / financial consistency. Risk: high. Keywords: ledger, double entry, journal, debit credit, immutable, reconciliation, clearing, balance, append-only.
- Sources (read 2026-12-26):
  - Stripe, "Ledger: Stripe's system for tracking and validating money movement" (Ilya Ganelin, 2024-02-16), https://stripe.com/blog/ledger-stripe-system-for-tracking-and-validating-money-movement
  - Square, "Books, an immutable double-entry accounting database service" (Łukasz Strzałkowski, 2019-10-16), https://developer.squareup.com/blog/books-an-immutable-double-entry-accounting-database-service/
- Problem: Balances, payouts or credits are stored as a mutable number in a table. Errors, retries and later interventions cannot be explained or reconciled.
- Summary:
  - Square: The old billing had tables with adjustments, a balance available only through expensive grouping, no way to split a payment across several payouts, and no safeguard against inconsistency (e.g. `payout_id` set to null). New: "Books" with double-entry bookkeeping.
  - Every booking (journal entry) must sum to 0: every cent debited appears elsewhere as an addition. Three tables: books (accounts with a balance), journal_entries, book_entries (debit +, credit -, plus a version counter per book).
  - Journal and entry rows are only inserted, never changed. An error is fixed with a correcting entry, and the trail remains. The balance is available as a single row (no summing needed).
  - The tenant ("shelf") comes first in the indexes so that users do not slow each other down. ~20 TB, a team of three people (according to the source, as of 2019).
  - Stripe Ledger: an immutable event log, money flow as movement between accounts. Questions per money flow: "Clearing" (are the intermediate accounts at 0 at rest?), timeliness, completeness. A missing or wrongly assigned event creates an unbalanced intermediate balance that a simple query finds.
  - Numbers from the Stripe text: 5 billion events per day, 99.99% of the volume checked within 4 days; more than 99.9999% explainable (their own claim, not independently checked).
- What the companies decided: Double-entry bookkeeping as the basic building block, because it makes correctness mathematically checkable (sum = 0) and makes classes of errors visible. Stripe: the ledger models the work of the systems instead of being just a derived data set.
- Rule: When money, balances, credits or points move: change them only through a new booking with a contra account, make a retry with the same booking ID have no effect (see `idempotency.md`), and regularly check that the sum of all rows = 0 and intermediate accounts = 0.
- When not to use: Purely informational counters without financial effect, or very small projects where the payment company (e.g. the payment provider) keeps the books and you only store receipts. Then reconciling with its export is enough.

## Verify
(a) Static:
```
rg -n -i "balance|credits?|wallet" --glob '!node_modules' --glob '!*.lock' .
rg -n -i "balance\s*[-+]?=|balance:\s*\{\s*(increment|decrement)|\.update\(.*balance|SET\s+balance" --glob '!node_modules' .   # Balance changed directly?
rg -n "model (Ledger|Journal|Entry|Transaction|Account)" prisma/schema.prisma          # Prisma: are there journal models?
rg -n -i "delete|update" --glob '*ledger*' --glob '*journal*' .                        # Changes to bookings?
rg -n -i "debit|credit|journal|ledger" --type py .                                     # Python
rg -n -i "idempotency|unique.*(ref|key|id)|(ref|key|id)\b.*@unique" prisma/schema.prisma                          # unique booking ID?
```
| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Is the balance overwritten/incremented directly (without an entry row)? | | | Derive the balance from bookings, keep the intermediate state only as a cache |
| Does every movement have at least two rows that sum to 0 (DB constraint or transaction)? | | | Both rows in one transaction, check before commit |
| Are entry rows immutable (no UPDATE/DELETE, DB permissions or trigger)? | | | Revoke permissions, correct via a reversing entry |
| Does every booking have a unique external reference (UNIQUE) against double booking? | | | UNIQUE on (source, reference) |
| Is there a regular reconciliation (sum 0, intermediate accounts 0, comparison with the payment provider)? | | | Daily job with an alert |
| Amounts as integers in the smallest unit with a currency, not floats? | | | Int/Decimal, currency as a column |

(b) Dynamic (local fixture server):
```
python3 tests/fixtures/ledger_server.py bad 19411 &  python3 tests/saas-ledger.py http://127.0.0.1:19411   # RESULT: gap
python3 tests/fixtures/ledger_server.py good 19412 & python3 tests/saas-ledger.py http://127.0.0.1:19412   # RESULT: ok
```
The test makes a valid booking, repeats the same ID, tries an unbalanced booking (sum of 1000 cents) and a PUT/DELETE on a booking. It is only usable against your own system if that system provides `POST /journal` and `GET /trial`; otherwise use it as a template for your own test (database: `SELECT SUM(amount) FROM entries` must be 0).
Not verified: concurrency/locks, correctness of reconciliation with real banks, currency conversion.

Self-assessment: source 2, core idea 2, rule/when not to use 2, checks 2, diversity 1 (two independent sources; Square's text is from 2019, the Stripe numbers are their own claims) = 9/10.
