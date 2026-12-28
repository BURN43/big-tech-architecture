# Taxes on SaaS invoices: EU VAT, VAT ID outage, US sales tax, frozen invoices, credit notes
**Not tax advice.** This shows which facts your software must collect and keep. Rates, registrations and special cases belong to a tax adviser.

- Topic: Indirect tax on digital services. Risk: high (tax owed later from your own margin, wrong invoices). Keywords: vat, sales tax, gst, reverse charge, vat id, vies, oss, location evidence, economic nexus, merchant of record, stripe tax, rounding, invoice snapshot, credit note.
- Sources (all read 2026-12-28):
  - VAT Directive 2006/112/EC, consolidated 2025-04-14, https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:02006L0112-20250414 (Art. 44, 45, 58, 59c, 90, 196, 219, 226, 369, 369k)
  - Implementing Regulation (EU) 282/2011, consolidated, https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:02011R0282-20250414 (Art. 18, 24b, 24f, 63c)
  - European Commission: interface file of the VAT ID register VIES, https://ec.europa.eu/taxation_customs/vies/checkVatService.wsdl; Your Europe, cross-border VAT, https://europa.eu/youreurope/business/taxation/vat/cross-border-vat/index_en.htm
  - Stripe docs (page dates not given): tax IDs https://docs.stripe.com/billing/customer/tax-ids, zero tax https://docs.stripe.com/tax/zero-tax, rounding https://docs.stripe.com/tax/calculating and https://docs.stripe.com/billing/taxes/tax-rates, thresholds https://docs.stripe.com/tax/monitoring, merchant of record https://docs.stripe.com/payments/managed-payments, credit notes https://docs.stripe.com/invoicing/integration/programmatic-credit-notes
  - US Supreme Court, South Dakota v. Wayfair (2018), https://www.law.cornell.edu/supremecourt/text/17-494
  - US states: South Dakota https://dor.sd.gov/businesses/taxes/sales-use-tax/, Texas https://comptroller.texas.gov/taxes/sales/remote-sellers.php and https://comptroller.texas.gov/taxes/publications/94-127.php, California https://www.cdtfa.ca.gov/industry/wayfair.htm
- Problem: The tax depends on who buys, where they are and when. Software often stores only the total, trusts any VAT ID, treats an outage as an answer, or computes old invoices with today's rate.
- Summary (core idea):
  - **Business customer in another EU country:** taxed where the customer is established (Art. 44), and the customer owes the VAT (Art. 196). The invoice shows no VAT, but both VAT IDs and the words "Reverse charge" (Art. 226). A business in your own country normally pays your VAT.
  - **Consumer in the EU:** electronic services are taxed where the consumer lives (Art. 58). Exception: a supplier established in only one member state may stay with home VAT while cross-border consumer sales are at most EUR 10,000 in the current and the preceding year (Art. 59c). Above it, the new rule applies from that moment.
  - **VAT ID check:** the supplier may treat an EU customer as a business if the ID is confirmed valid **and** the name and address belong to it (Art. 18). VIES knows errors such as `MS_UNAVAILABLE` (a member state does not answer). That is not "invalid". Stripe retries VIES outages, but checks only the number, so the name is your job. Stripe Tax applies reverse charge as soon as the **format** fits, whatever the register says.
  - **Location evidence:** two items that do not contradict each other, for example billing address, IP address, bank details or SIM country (Art. 24b, 24f). One item can be enough up to EUR 100,000 of such sales in the current and preceding year, if it comes from a third party. Records for the EU one-stop shop (OSS, one VAT return for all EU countries) are kept for ten years (Art. 369 and 369k).
  - **United States:** since Wayfair, a state can oblige sellers without any presence there. In that case the law covered sellers with more than $100,000 or 200 transactions a year. Rules differ: South Dakota now names more than $100,000 in gross sales. Texas has a safe harbor below $500,000 in twelve months, counts taxable **and** nontaxable sales, and taxes data processing services. California's $500,000 counts tangible goods. So per state you need three answers: is the threshold reached, are we registered, is SaaS taxable?
  - **Zero has many reasons.** Stripe's `taxability_reason` separates, for example, `reverse_charge` and `not_collecting`. The second can mean "not registered" or "product marked nontaxable".
  - **Rounding:** Stripe Tax adds up amounts with the same rate, rounds half up and spreads the result over the lines. With manual rates, you can round per line or per invoice. In Stripe's example that is 95.46 against 95.45 USD. Both are consistent; mixing them is not.
  - **Changes after issue:** a later price cut or cancellation reduces the taxable amount (Art. 90). A document that changes an invoice must refer to it "specifically and unambiguously" (Art. 219).
- Decision: Calculate tax once, at the time of invoice, and store all inputs and results on the invoice. Later corrections are new documents.

| Option | Who owes the tax to the state | Fits when | Price of it |
|---|---|---|---|
| Merchant of record (reseller, for example Stripe Managed Payments) | The reseller for covered sales | Small team, digital goods, many countries | Fee, less control of checkout, own limits on products and countries |
| Tax engine (for example Stripe Tax) | You | Many countries, own checkout, in-house finance | You register, file and check the settings yourself |
| Own rules | You | One country, few cases, clear advice | You maintain rates, rules and evidence |

- Rule:
  1. If the customer is a business in another EU country and ID **and** name are confirmed, then reverse charge with both IDs, wording and check result on the invoice. Otherwise treat as a consumer.
  2. If VIES does not answer, then store `pending`, let the sale go on with VAT, and repeat the check. After confirmation, issue a credit note and a new invoice. (Own rule; your adviser may prefer to hold the invoice.)
  3. If a consumer buys, then store two matching location items. If they contradict each other, ask for the address instead of guessing.
  4. If tax is zero, then store the reason. "Zero" without a reason is a bug.
  5. If a US sale happens, then store the state and add it to the state total even if no tax was charged. Alarm before the threshold, for example at 80% (own value).
  6. If an amount is computed, then use whole cents and exact rates, one rounding method, and `net + tax = total`. A combined US rate can have three decimals, so whole percent or basis points are too coarse.
  7. If an invoice is issued, then nobody edits it. A credit note uses the rate of the invoice, not today's rate, names its number, and all credit notes together never exceed it.
- When not to use: If a merchant of record sells everything, do not build your own tax logic; you still need its statements for bookkeeping. If you sell only in your own country, one rate with a snapshot is enough until the first foreign sale. Do not register in states or countries as a precaution without advice, because registration creates filing duties.
- Related: [subscription-billing-state-machine-dunning-proration](subscription-billing-state-machine-dunning-proration.md), [saas-ledger-double-entry-bookkeeping](saas-ledger-double-entry-bookkeeping.md), [saas-metering-usage-billing](saas-metering-usage-billing.md), [price-and-quantity-tampering](price-and-quantity-tampering.md) (country and customer type also come from the client).

## Verify
(a) Static (a search without a hit is `unclear`, not `ok`):
```
# 1 Where is tax decided?
rg -n -i '\b(vat|sales_?tax|tax_?(rate|amount|behavior|exempt|id|ids)|automatic_?tax|reverse_?charge|taxability_?reason)\b' -g '!**/node_modules/**' -g '!*.lock' .
# 2 Rate written into the code; every hit needs a date and an owner
rg -n -i '(vat|tax)[a-z_]*["'\'']?\s*[:=]\s*(Decimal\(["'\'']?)?(0?\.\d+|\d{1,2}(\.\d+)?)\b|\*\s*(1|0)?\.(0[5-9]|1\d|2\d)\d*\b|\b[01]?\.(0[5-9]|1\d|2\d)\d*\s*\*' -g '!**/node_modules/**' .
# 3 Money as a decimal number
rg -n -i '(amount|price|total|net|tax|vat)[a-z_]*\b.{0,30}(toFixed|parseFloat|float\(|Math\.round)|(toFixed|parseFloat|float|Math\.round)\(.{0,30}(amount|price|total|net|tax|vat)' -g '!**/node_modules/**' .
# 4 Outage of the register: what happens on an error?
rg -n -i -A8 'vies|checkVat|MS_UNAVAILABLE|SERVICE_UNAVAILABLE|tax_id\.updated|vat_?(id_?)?(valid|check|status)' -g '!**/node_modules/**' .
# 5 Issued invoices changed in place
rg -n -i 'update\s+("?\w+"?\.)?"?invoices?\b|invoices?\.(update|updateMany|upsert|save|findByIdAndUpdate|findOneAndUpdate)\(|\.update\(\s*\w*invoices?\b|from\(["'\'']invoices?["'\'']\)\s*\.(update|upsert)\(' -g '!**/node_modules/**' .
# 6 Credit notes and their link to the invoice
rg -n -i 'credit_?notes?|credit_?for|creditNote|corrects_?invoice' -g '!**/node_modules/**' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Invoice stores rate, tax, country, reason, IDs, check result, evidence? | | | Snapshot columns, filled at issue |
| ID check: number, name and time stored, outage = `pending`? | | | Status field with four values, retry job |
| Customer ID with valid format but unconfirmed: who carries the risk with your tax provider? | | | Listen for the check result, own rule for `unverified` |
| Two matching location items per consumer sale? | | | Store billing country and card or IP country |
| US sales per state including untaxed ones, alarm before the threshold? | | | Monthly total per state |
| Every zero tax has a reason? | | | Required field |
| Sums in whole cents, one rounding method, invoice equals payment? | | | Integer amounts, audit below in CI |
| Issued invoice protected against changes? | | | Block updates in the database, credit note path |
| Credit note: old rate, invoice number, upper limit? | | | Copy the rate from the invoice row |
| Do your records stay readable for ten years, also after a provider change? | | | Yearly export |

(b) Dynamic. The audit reads **your own invoices** from a JSON export (offline, use test data or leave out names):
```
python3 tests/saas-tax.py audit invoices.json
```
The form is described at the top of the script. It checks sums, rounding, duplicate numbers, zero without a reason, reverse charge (IDs, wording, check result), location evidence and credit notes. A credit note without its invoice in the file gives `unclear`. It does **not** know real tax rates.

App test against the bundled example. All rates and IDs there are invented:
```
python3 tests/fixtures/saas_tax_server.py bad 19721 &   python3 tests/saas-tax.py http://127.0.0.1:19721   # RESULT: gap
python3 tests/fixtures/saas_tax_server.py good 19722 &  python3 tests/saas-tax.py http://127.0.0.1:19722   # RESULT: ok
python3 tests/saas-tax.py selftest
```
It covers: business abroad and at home, invalid ID, ID of another company, register outage with later correction, consumer abroad, contradicting evidence, US state missing, untaxed state above the threshold, rounding, rate change after issue, credit notes, edits. In a Stripe sandbox, the tax IDs `000000000`, `111111111` and `222222222` give the results valid, invalid and pending for ever.

Not verified: live calls to VIES or Stripe, current tax rates, the law of single states beyond the pages above, taxability of SaaS per state, United Kingdom and other countries, national invoice and e-invoicing rules, currency conversion, the small-seller exceptions in the fixture. No rounding rule was found in the EU texts read; the rounding rule here is an own rule in line with Stripe's docs.

Score according to QUALITY.md from an independent review (2026-12-28): 9/10. Source 2, core idea 2, rule/when not to use 2, checks 1.5 (the audit needs an export in its own form, the flow the routes of the fixture), variety 1.5 (provider side only from Stripe).
