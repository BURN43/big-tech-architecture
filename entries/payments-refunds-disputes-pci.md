# Refunds, disputes (chargebacks) and PCI DSS scope for a SaaS
**Not legal or audit advice.** Card network rules, your contract with the payment provider and your acquirer (the bank side of card acceptance) have the last word.

- Topic: Money that goes back, and card data that must never arrive. Risk: high (money paid out twice, books that do not match, card data in your logs). Keywords: refund, partial refund, chargeback, dispute, inquiry, evidence, early fraud warning, tc40, dispute rate, vamp, credit note, pci dss, saq a, hosted fields, hosted checkout, iframe, cvc, asv scan.
- Sources (all read 2026-12-28; the Stripe and Adyen pages show no date):
  - Stripe docs: "Refund and cancel payments" https://docs.stripe.com/refunds, refund object https://docs.stripe.com/api/refunds/object, "Idempotent requests" https://docs.stripe.com/api/idempotent_requests, "Issue credit notes" https://docs.stripe.com/invoicing/dashboard/credit-notes, "Cancel subscriptions" https://docs.stripe.com/billing/subscriptions/cancel
  - Stripe docs: "How disputes work" https://docs.stripe.com/disputes/how-disputes-work, "Respond to disputes" https://docs.stripe.com/disputes/responding, best practices https://docs.stripe.com/disputes/best-practices, dispute object https://docs.stripe.com/api/disputes/object, event types https://docs.stripe.com/api/events/types, "Measuring disputes" https://docs.stripe.com/disputes/measuring, "Monitoring programs" https://docs.stripe.com/disputes/monitoring-programs
  - Stripe docs: "Integration security guide" https://docs.stripe.com/security/guide
  - Adyen docs: "Refund a payment" https://docs.adyen.com/online-payments/refund, "API idempotency" https://docs.adyen.com/development-resources/api-idempotency, "Dispute timeframes" https://docs.adyen.com/risk-management/understanding-disputes/dispute-timeframes, "PCI DSS compliance guide" https://docs.adyen.com/development-resources/pci-dss-compliance-guide
  - PCI Security Standards Council (PCI SSC, publishes the standard): blog on the SAQ A changes https://blog.pcisecuritystandards.org/important-updates-announced-for-merchants-validating-to-self-assessment-questionnaire-a, FAQ 1588 (February 2025) https://www.pcisecuritystandards.org/faqs/1588/, FAQ 1604 (June 2026) https://www.pcisecuritystandards.org/faqs/1604/, FAQ 1280 (October 2023) https://www.pcisecuritystandards.org/faqs/1280/, FAQ 1331 (August 2026) https://www.pcisecuritystandards.org/faqs/1331/
- Problem: A refund looks like one API call. In fact it can wait, fail days later, run twice, or meet a dispute that takes the same money again. And one text field or log line can bring card data into a system that was built to stay free of it.

## Summary (core idea)
**Refunds**
- Full, partial or several partial refunds are possible, together never more than the payment (Stripe, Adyen). At Adyen, chargebacks count too.
- A refund is a **process**. Stripe knows `pending`, `requires_action`, `succeeded`, `failed`, `canceled`. With too little balance, a card refund stays pending and fails after 45 days. A failed refund means: the customer has no money, and you must pay another way. The bank sends the amount back to Stripe, which can take up to 30 days. `requires_action` means: Stripe waits for bank details from the customer. `canceled` is a kind of failure. At Adyen, a `REFUND` message with success only says that the request passed the checks and was sent on. The card network can still reject the refund a few days later (`REFUND_FAILED`).
- **Mechanism (own design):** under one row lock, compute `left = payment - paid back - on its way - still owed after a failure - taken by disputes`. Refuse if the amount is higher, and store the refund as `pending`. Only then call the provider with the same key. `requires_action` counts as on its way. Example: payment 1000, 400 pending: a second refund of 700 is refused. Payment 1000, 300 lost in a partial dispute: at most 700 can go back.
- **Keys expire.** Stripe may remove keys once they are at least 24 hours old, Adyen keeps them 7 to 14 days. After that, a repeat is a new refund. So your own table needs a unique key that never expires (own conclusion).
- **Books:** old rows stay. On request: `refunds +400, refunds_in_transit -400`. On success: `refunds_in_transit +400, provider_balance -400`. On failure the money comes back, but the promise stays: `refunds_in_transit +400` (or `provider_balance +400`, if it had already succeeded), `customer_payable -400`. When you pay another way: `customer_payable +400, bank -400`. Stripe does not return its original processing fee, so the sale does not go back to zero.
- **Invoice:** a credit note reduces a finalized invoice. At Stripe it does **not** pay money back by itself. Refund and credit note are two steps that must match. An issued credit note stays frozen: a failed payout changes the payment, not the document. If the credit itself was wrong, a new document corrects it. Rule and reasons: [invoices-numbers-credit-notes-e-invoicing](invoices-numbers-credit-notes-e-invoicing.md).

**Disputes**
- The cardholder's bank opens a dispute. At Stripe, the disputed amount **and a fee** leave your balance. Won: the amount comes back. Lost: nothing more to pay. The fee for a received dispute is generally kept. It depends on country and contract (named exceptions: Mexico, and some card payments of businesses in the euro payments area SEPA). A second fee for a manual answer can apply and comes back if you win.
- **Book the money, not the case.** Stripe reports the movement with `charge.dispute.funds_withdrawn` and the return with `charge.dispute.funds_reinstated`. `charge.dispute.created` only opens the case: store status, deadline and alarm. It also arrives for inquiries: Stripe's own workflow template for inquiries starts on this event and checks for `warning_needs_response` (not tested live). Use the ID of the balance movement as the key of the booking, so a second event cannot book it again (own design).
- **Inquiry** (`warning_*`): the bank only asks. No money moves, and Stripe does not count it as a dispute while it stays an inquiry. Always answer. A full refund can settle it, a partial one does not stop a dispute. If it becomes a dispute, answer again.
- While a dispute is open, Stripe allows no separate refund. The bank may ask for the full amount although you already refunded a part. Then still answer, with amount and date of the refund. With bank debits, a refund during a dispute can pay the customer twice.
- States: `needs_response`, `under_review`, `won` or `lost`. `lost` can still become `won`, and some disputes are born as `lost`. `prevented` and `appeal_*` also exist: send a status your code does not know to a person.
- One payment can have several disputes in rare cases, and a dispute can cover only a part. Keep one row per dispute and handle each one alone.
- **Deadlines:** customers usually have 120 days (Adyen: up to 540 in some cases). You usually have 7 to 21 days at Stripe. Use the date in the dispute, not a fixed number. No answer by then is a loss. The first answer can be sent only **once**. Some disputes allow no answer; then Stripe's `due_by` is 0 or empty.
- **Early fraud warning:** the card network reports suspected fraud. It is not a dispute and moves no money, but many become one. A refund does not delete the warning. According to Stripe's analysis, a proactive refund helps most when the amount is no higher than the dispute fee.
- **Rate:** disputes count whether you win or lose. Example from Stripe: 1,000 payments and 10 new disputes in a week are 1% activity. More than 0.75% is excessive by the standard of the card industry, as cited by Stripe. Visa's program adds fraud warnings to disputes, so one payment can count twice. As listed by Stripe, the first level starts at 5 cases and 0.5%. The second starts at 1,500 cases and 1.5% (in Central and Eastern Europe, Middle East and Africa: 150 and 2.2%). Mastercard counts chargebacks even after a refund.

**PCI DSS (the security standard for card data)**
- If card data passes through your server, Stripe speaks of more than 300 controls that may apply. With a hosted page or hosted fields (iframes of the provider), the number goes from the customer's browser straight to the provider. This **reduces** your scope, it does not end it (Stripe, Adyen).
- **SAQ A** is the short self-assessment form for merchants who hand over all card data functions and never store, process or send card data electronically. All parts of the payment form must come only and directly from a compliant provider.
- **Since 31 March 2025,** requirements 6.4.3 (scripts on the payment page), 11.6.1 (detect changes to the page) and 12.3.1 are no longer in SAQ A. Instead you confirm that your site is not open to script attacks on your e-commerce system. FAQ 1588: this applies to **embedded** forms, not to a redirect or a fully outsourced page. Two ways: use techniques such as 6.4.3 and 11.6.1 yourself, or get the provider's confirmation that its solution protects you if installed as described. The two requirements still exist in PCI DSS itself.
- **Scans:** external vulnerability scans by an approved vendor (ASV, requirement 11.3.2) apply in SAQ A to redirect **and** iframe merchants (FAQ 1604).
- **CVC:** never keep it after authorization, not even encrypted or with consent. Recurring payments do not need it (FAQ 1280). Stripe says you may store card type, last four digits and expiry date.
- **What stays with you:** the yearly proof, the choice and yearly check of the provider, a list of who is responsible for what, updates, access rights and scripts on your site, an incident plan. Your acquirer or the card brands decide which form they accept.

## Decision
| Option | Card data path | Script duty in SAQ A | Fits when |
|---|---|---|---|
| Redirect to a hosted payment page | Only at the provider | The script criterion does not apply; scans still do | Default for a small team |
| Embedded fields (iframe) | From the iframe to the provider | You must confirm protection against script attacks | The form must stay inside your page |
| Own card form or own API with card numbers | Through your page or server | SAQ A is not possible | Only with a security team and a real need |

- Rule:
  1. If someone wants a refund, then require role, amount limit, reason and idempotency key, and write an audit entry in the same transaction. Above the limit, a second person decides (own rule).
  2. If the same key comes again, then return the first refund. If the content differs, then refuse.
  3. If a refund is `pending`, then show "on its way", block the amount and do not call it done. The same goes for `requires_action`; then also ask the customer for the bank details. If it ends as `failed` or `canceled`, even after success, then book the amount as a debt to the customer, keep the credit note, open a task for a person and pay another way, once. The VAT side of a failed refund is in rule 9 of [invoices-numbers-credit-notes-e-invoicing](invoices-numbers-credit-notes-e-invoicing.md).
  4. If a refund is decided, then issue one credit note for exactly this amount. Waiting for the confirmation is also possible; choose one way with your tax adviser (own rule). A confirmed full refund ends the access that this payment bought, a partial one does not (own default; write yours into the terms). If the payment belongs to a subscription, then decide about the subscription too: cancel now, at the end of the period, or keep it. Otherwise it charges again, and the next paid invoice opens the access again.
  5. If the provider withdraws or returns dispute money, then book exactly this movement. If an inquiry opens, then book nothing, keep refunds possible, and store the deadline. If a dispute opens, then block refunds, store the deadline, raise an alarm three days before it, and store a decision about access. Suggestion: reading and export stay open, new paid use stops (own rule). At Stripe, a subscription keeps running after a dispute by default, which can bring more disputes; a dashboard setting can cancel it instead.
  6. If a refund is pending at that moment, or finished refunds and the dispute are together above the payment, then raise an alarm: the money may leave twice. If the dispute is lost, then its amount can no longer be refunded. What a lost dispute means for invoice and tax was not checked: ask your tax adviser.
  7. If you answer, then collect first and send once: invoice, terms accepted, usage log, mails, refunds with date. Send only what the case needs, because it contains personal data.
  8. If a fraud warning arrives, then a person or a rule decides: refund, block or wait. Store the reason. Do not count it as a dispute.
  9. If disputes per payment of the month pass 0.5% (own alarm value, below the 0.75% above), then act. With few payments, look at the number too: 1 of 50 is already 2%.
  10. If any field of yours could take a card number, also "reason" or a support ticket, then refuse or mask it before storing and logging.
- When not to use: If a merchant of record sells for you, it handles refunds, disputes and card data; check its contract and book its statements. Payment by bank transfer has no card disputes. If nothing has been captured yet, cancel the payment instead of refunding (Adyen refunds only after capture). If you process card data for others, SAQ A does not fit.
- Related: [invoices-numbers-credit-notes-e-invoicing](invoices-numbers-credit-notes-e-invoicing.md) (frozen documents, corrections), [saas-ledger-double-entry-bookkeeping](saas-ledger-double-entry-bookkeeping.md), [idempotency](idempotency.md), [payment-webhook-forgery](payment-webhook-forgery.md) (signature of these events), [subscription-billing-state-machine-dunning-proration](subscription-billing-state-machine-dunning-proration.md), [saas-taxes-vat-sales-tax](saas-taxes-vat-sales-tax.md) (tax on credit notes), [permissions-roles-and-escalation](permissions-roles-and-escalation.md), [security-browser-xss-csp-csrf](security-browser-xss-csp-csrf.md), [supply-chain-dependencies-and-build-scripts](supply-chain-dependencies-and-build-scripts.md).

## Verify
(a) Static (a search without a hit is `unclear`, not `ok`):
```
# 1 Every place that sends money back; each one needs a key, a cap, a role and an audit entry
rg -n -i -A6 'refunds?(\(\))?(\.|->|::)create|(create|issue|process)_?refund|refund_?payment|(\.|->)refund\(|refundCapturedPayment|/refunds?\b' -g '!**/node_modules/**' .
# 2 Which outcomes are handled? Compare the hits with the event list in the table
rg -n -i 'refund\.(created|updated|failed)|charge\.refunded|REFUND_FAILED|REFUNDED_REVERSED|PAYMENT\.CAPTURE\.(REFUNDED|REVERSED)|dispute\.(created|updated|closed|funds_)|early_fraud_warning|chargeback|due_by' -g '!**/node_modules/**' .
# 3 Old payment or ledger rows changed or deleted
rg -n -i '(update|delete from)\s+(only\s+)?["`]?(\w+["`]?\.["`]?)?\w*(ledger|payment|refund|transaction|journal)\w*|\.(update|delete)\(\s*\w*(ledger|payment|refund|transaction|journal)|(ledger|payment|refund|transaction|journal)\w*\b.{0,80}(\.|->)(update|updateMany|upsert|delete|deleteMany|destroy|save)\(' -g '!**/node_modules/**' .
# 4 Card fields in your own forms, tables or types
rg -n -i 'card[_-]?(number|num\b|no\b|cvc|cvv|csc|code|exp)|\bcc[_-]?(number|num|csc|exp)|\b(pan|cvv2?|cvc2?|security[_-]?code)\b' -g '!**/node_modules/**' .
# 5 Whole requests in the log or error report; read whether a payment route is among them
rg -n -i '((log(ger)?|console)\.\w+|\bprint(ln|f)?|error_log|capture_?(exception|message|event)|set_?(extra|context))\(.*(req(uest)?\.(body|json|data|form|post)|\br\.body|\$_post|params|payload|card)' -g '!**/node_modules/**' .
# 6 Credit notes next to refunds
rg -n -i 'credit_?(notes?|memos?)' -g '!**/node_modules/**' .
# 7 Protection of the page that holds or links to the payment form
rg -n -i 'content-security-policy|contentSecurityPolicy|script-src|integrity=|helmet\(|googletagmanager|gtag\(' -g '!**/node_modules/**' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Upper limit counts pending refunds and dispute money and is checked under a lock? | | | Row lock on the payment, reserve before the call |
| Unique key in your own table, passed on to the provider? | | | Unique index, same key in the header |
| `refund.failed`, `charge.refunded`, `charge.dispute.created`, `.updated`, `.closed`, `.funds_withdrawn`, `.funds_reinstated`, `radar.early_fraud_warning.created` (or your provider's names) handled? | | | One handler per event, unknown object = try again later |
| Role, limit, reason, audit entry? | | | Check on the server, entry in the same transaction |
| Counter booking, old rows unchanged? | | | Block updates in the database |
| One credit note per refund, never changed, failed refund booked as a debt? | | | Create it with the refund in one transaction |
| Dispute: money booked when withdrawn and returned, inquiry not booked, deadline alarm, access decision? | | | Handler for the two money events, one daily job |
| Dispute rate per month with won cases? | | | One query, alarm |
| No card number or CVC in tables, logs, error reports, tickets? | | | Hosted fields, masking before the log |
| Payment page: every script known, provider confirmation or own protection on file? | | | List of scripts, CSP, letter of the provider |
| SAQ type agreed with the acquirer, scans booked, provider proof of this year? | | | Yearly date with an owner |

(b) Your own data, offline. The first reads an export of payments, refunds, disputes, credit notes and ledger, the second a saved payment page:
```
python3 tests/payments-refunds.py audit export.json
python3 tests/payments-refunds.py page checkout.html --provider js.provider.example --allow www.shop.example
```
The form of the export stands at the top of the script. Use test data or leave out names. Unknown statuses and references end as `unclear`, not `ok`. The card number search uses first digits, length and check digit, so a long ID can match by chance: look before you panic. The page check does not see scripts that other scripts add later.

(c) Dynamic, only against the bundled example or your own test server with the same routes. It never contacts a provider:
```
python3 tests/fixtures/refunds_server.py bad 19741 &   python3 tests/payments-refunds.py http://127.0.0.1:19741   # RESULT: gap
python3 tests/fixtures/refunds_server.py good 19742 &  python3 tests/payments-refunds.py http://127.0.0.1:19742   # RESULT: ok
python3 tests/payments-refunds.py selftest
```
The selftest switches on each of the 66 built-in flaws alone and expects the matching finding. A clean result for simultaneous refunds is no proof, a short race can be missed: read the lock in the code too.

Not verified: live behavior of Stripe or Adyen, the fee amounts (contract or price list), the original rules of Visa and Mastercard (numbers are as listed by Stripe and can change), dispute rules for bank debits and wallets in detail. The official SAQ A form could not be opened (access refused). Only a copy of the January 2025 text, published by a third party, was read; it asks for scans at least every three months. Whether a newer version exists was not found: take the current form from the PCI SSC. According to FAQ 1331, a form is a reporting tool and does not decide alone which requirements apply.

Score according to QUALITY.md: 8/10, given by an independent second review (the first one gave 7/10). Source 2, core idea 2, rule/when not to use 1.5, checks 1.5, variety 1 (three organizations, but most dispute facts come from Stripe). The must-fix points of the second review were worked in afterwards; that last change was tested, but not reviewed again.
