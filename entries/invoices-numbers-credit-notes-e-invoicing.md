# Invoices: number series, frozen invoices, credit notes, e-invoicing (EU and Germany)
**Not tax advice.** This shows what your software must guarantee. Which rules apply to your company belongs to a tax adviser.

- Topic: Issuing invoices in a SaaS. Risk: high (double numbers, changed invoices, invoices the customer cannot use for VAT). Keywords: invoice number, number range, sequence, gapless, counter, finalize, draft, void, credit note, cancellation, retention, e-invoice, EN 16931, XRechnung, ZUGFeRD, Factur-X, KoSIT validator, ViDA.
- Sources (all read 2026-12-28):
  - VAT Directive 2006/112/EC, consolidated 2025-04-14, https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:02006L0112-20250414 (Art. 217 to 219, 226, 232, 233, 244, 247; records of the special schemes: 369, 369k, 369x); ViDA Directive (EU) 2025/516, https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=OJ:L_202500516
  - German VAT Act (UStG): section 14 https://www.gesetze-im-internet.de/ustg_1980/__14.html, 14b https://www.gesetze-im-internet.de/ustg_1980/__14b.html, 14c https://www.gesetze-im-internet.de/ustg_1980/__14c.html, 27(38) https://www.gesetze-im-internet.de/ustg_1980/__27.html; UStDV section 31(5) https://www.gesetze-im-internet.de/ustdv_1980/__31.html; Fiscal Code (AO) section 146(2a), (2b), (4) https://www.gesetze-im-internet.de/ao_1977/__146.html and 147(3) https://www.gesetze-im-internet.de/ao_1977/__147.html
  - German Federal Ministry of Finance: VAT application decree (UStAE), status 2026-11-13, sections 14.1, 14.3, 14.5, 14.11, 14b.1, 17.1(2), 22.3a(5) (only these), https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Umsatzsteuer/Umsatzsteuer-Anwendungserlass/Umsatzsteuer-Anwendungserlass-aktuell.pdf?__blob=publicationFile; e-invoice letter of 2026-10-15 (in part), https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Umsatzsteuer/Umsatzsteuer-Anwendungserlass/2026-10-15-obligatorische-elektronische-rechnung.pdf?__blob=publicationFile; e-invoice FAQ, https://www.bundesfinanzministerium.de/Content/DE/FAQ/e-rechnung.html
  - KoSIT (publisher of XRechnung), https://xeinkauf.de/xrechnung/ and validator rules https://github.com/itplr-kosit/validator-configuration-xrechnung; FeRD (publisher of ZUGFeRD), https://www.ferd-net.de/standards/zugferd
  - PostgreSQL docs, current: https://www.postgresql.org/docs/current/functions-sequence.html, https://www.postgresql.org/docs/current/sql-createsequence.html, https://www.postgresql.org/docs/current/explicit-locking.html
  - Stripe docs (page dates not given): numbering https://docs.stripe.com/invoicing/customize, states https://docs.stripe.com/invoicing/integration/workflow-transitions, changes after finalizing https://docs.stripe.com/invoicing/invoice-edits, overview https://docs.stripe.com/invoicing/overview, credit notes https://docs.stripe.com/api/credit_notes/create
- Problem: Numbers are often taken from the row ID, from `max(number) + 1` or when the draft is created. Then numbers are doubled, visible gaps appear that nobody can explain, or an old invoice shows today's customer address. Many teams also believe that a PDF sent by e-mail is an e-invoice.
- Summary (core idea):
  - **The law wants unique, not gapless.** EU: "a sequential number, based on one or more series, which uniquely identifies the invoice" (Art. 226). The text does not mention gaps. Germany: consecutive number, one or more series, given once (UStG section 14(4) no. 4). The ministry says plainly that a gapless sequence is not mandatory (UStAE 14.5(10) and (11)). Other countries were not checked. An unexplained gap still raises the question whether an invoice is missing, so this entry aims at unbroken numbers (own rule).
  - **Series:** the issuer chooses how many, for example per year, branch or product. Each invoice must clearly belong to one series (UStAE 14.5(11)). Own rule: at least one series per legal entity, with the entity in the number, such as `DE1-2026-0042`. Stripe also keeps a separate sequence for each merchant of record.
  - **Number at finalizing.** A draft has no number, so a deleted draft leaves no hole. The number is the last step in the transaction that makes the invoice final.
  - **Why a sequence leaves gaps:** PostgreSQL does not take back a `nextval` value after a rollback, and says sequences "cannot be used to obtain 'gapless' sequences". Checked locally: 1, rollback, next value 2. A counter row is locked by its `UPDATE` until the transaction ends, so a rollback also takes back the number. The price: finalizations in the same series wait for each other. PostgreSQL calls the locking way "much more expensive".
  - **Final means frozen.** The invoice stores its own copy of customer, lines, rates and totals. German rules: a record may not be changed so that the original can no longer be determined (AO section 146(4)), and stored invoices may not be changed later (UStAE 14b.1(5)). Freeze the lines too, and credit notes just like invoices. Stripe is similar: after finalizing, amounts, discounts and customer data are fixed, only memo, footer and custom fields of an unpaid invoice can still change. Final invoices cannot be deleted, and "void" keeps the paper trail. Being stricter than Stripe here is our own rule.
  - **Corrections are new documents.** A document that amends an invoice must refer to it "specifically and unambiguously" (Art. 219). In Germany the old invoice number is usually enough, and the correction needs no new invoice number (UStAE 14.11(1)). Own rule: give it one anyway, from its own series, so it can be found.
  - **Name trap in Germany:** in VAT law "Gutschrift" means self-billing by the customer. Title a cancellation "Stornorechnung" and a correction "Rechnungskorrektur". Whoever shows too much tax owes it (UStG section 14c), so correct a wrong tax amount, do not ignore it.
  - **Retention is a minimum, not a deletion date.** Each EU country sets the period (Art. 247). Germany: 8 years from the end of the calendar year of issue (UStG section 14b(1)). Example: issued on 2026-03-01, kept at least until the end of 2034. It runs longer as long as the document matters for a tax whose assessment period is still open (AO section 147(3) sentence 5). Records for the EU One Stop Shop (one VAT return for sales to consumers in other EU countries) are kept 10 years from the end of the year of the sale (Art. 369k). The structured part must stay in its original form and machine readable.
  - **Place of storage** for businesses established in Germany (UStG section 14b(2), (4), (5)): in Germany. Electronic storage elsewhere in the EU is allowed with full online access for the tax office, and you must tell the tax office the place. Outside the EU, the tax office must approve it first on application (AO section 146(2b)). So check the region of your storage and backups. Businesses established elsewhere have their own rule in the same paragraph, not covered here.
  - **A PDF alone is not an e-invoice** in Germany. An e-invoice has structured data that can be processed electronically. XRechnung is pure XML. ZUGFeRD is a PDF/A-3 with XML inside; from version 2.0.1 it counts, except the profiles MINIMUM and BASIC-WL (UStAE 14.1). If the PDF and the XML differ, the XML prevails (FAQ). EN 16931 is the European standard behind both. The current EU text (Art. 217) still counts any electronic format; ViDA changes that.
  - **Validation finds two kinds of errors:** format errors (then it is no e-invoice) and broken business rules (relevant for VAT if a required detail is affected). It cannot find a wrong tax rate (UStAE 14.5(1)). The ministry recommends validation (FAQ), but does not make it a legal condition. It suggests keeping the validation report as evidence (UStAE 14.5(1)).
- German dates (sales between businesses established in Germany; UStG section 27(38)):

| From or until | Rule |
|---|---|
| Since 2025-01-01 | Every business must be able to receive e-invoices; an e-mail inbox is enough. Small businesses too. |
| Supplies until 2026-12-31 | Paper is still allowed, or another electronic format if the recipient agrees. Must be issued by 2026-12-31. The FAQ adds: accepted if issued and sent by 2027-06-30. |
| Supplies in 2027 | The same relief until 2027-12-31, only if the issuer's turnover in the previous year was at most EUR 800,000. EDI, an older data exchange between companies, also gets this year. |
| After that | E-invoice is the rule. Exceptions include consumers, many tax-exempt supplies, invoices up to EUR 250, small businesses under section 34a UStDV as issuer. Issuers without an establishment in Germany are not obliged. |

- Outlook ViDA (EU law, effect from 2030-07-01): only structured formats count as e-invoices. For cross-border business supplies the invoice is due within 10 days after the chargeable event, and a corrective invoice must state the number of the corrected one. National systems that existed on 2024-01-01 have until 2035-01-01 to adapt.
- Decision: How to give out numbers.

| Option | Gaps | Fits when | Price of it |
|---|---|---|---|
| Counter row per entity and series | None from rollbacks | Default for your own invoicing | Finalizations in one series run one after the other |
| Database sequence | Yes, after rollback or crash | Very many invoices per second in one series, gaps explained in writing | You must prove that no invoice is missing |
| Billing provider (for example Stripe) | Provider's logic | You do not issue invoices elsewhere | Numbering per account or per customer. Stripe says EU countries usually require it per account and sets this as default there, so do not switch it. Check e-invoice support yourself |

- Core in PostgreSQL. Entity and series come from the locked draft, never from the code. This exact block was run on a local PostgreSQL 16: 20 connections, 4,000 attempts on 400 drafts in two entities, about a quarter rolled back. Both series ended without a double or missing number. An unknown, an incomplete and an already final invoice used no number. The block shows numbering and freezing only: add columns for the customer copy, quantity, price and tax rate, and extend the check for required details. A direct `INSERT` or `UPDATE` can still set `final` with any number, so give the app user no right to write `status` and `no`, only to call the function (`security definer` with a fixed `search_path`).
```sql
create table invoice_series (entity text, series text, next_no bigint not null default 1 check (next_no > 0), primary key (entity, series));
create table invoices (id bigint generated always as identity primary key, entity text not null, series text not null, no bigint,
  status text not null default 'draft' check (status in ('draft', 'final')),
  foreign key (entity, series) references invoice_series, unique (entity, series, no), check ((status = 'draft') = (no is null)));
create table invoice_lines (id bigint generated always as identity primary key, invoice_id bigint not null references invoices on delete cascade, net_cents bigint not null);

create function finalize_invoice(p_id bigint) returns bigint language plpgsql as $$
declare inv invoices; n bigint;
begin
  select * into inv from invoices where id = p_id for update;      -- a second worker waits here
  if not found then raise exception 'unknown invoice'; end if;
  if inv.status = 'final' then return inv.no; end if;              -- repeat: same number, counter untouched
  if not exists (select from invoice_lines where invoice_id = p_id) then raise exception 'required details missing'; end if;
  update invoice_series set next_no = next_no + 1
    where entity = inv.entity and series = inv.series returning next_no - 1 into strict n;
  update invoices set status = 'final', no = n where id = p_id;
  return n;
end $$;

create function keep_invoice() returns trigger language plpgsql as $$
begin
  if old.status = 'final' then raise exception 'final invoices are frozen'; end if;
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;
create trigger keep_final before update or delete on invoices for each row execute function keep_invoice();

create function keep_lines() returns trigger language plpgsql as $$
declare s text;
begin
  for s in select status from invoices                             -- old and new parent; the lock waits for a running finalize
    where id in (case when tg_op <> 'INSERT' then old.invoice_id end, case when tg_op <> 'DELETE' then new.invoice_id end) for share
  loop
    if s = 'final' then raise exception 'lines of final invoices are frozen'; end if;
  end loop;
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;
create trigger keep_final before insert or update or delete on invoice_lines for each row execute function keep_lines();
-- a new series: insert one row into invoice_series; the foreign key refuses drafts for an unknown series
-- PDF, XML and e-mail come after the commit, as a job
```
- Rule:
  1. If the invoice is a draft, then it has no number. If a required detail is missing, then stop before the counter is touched.
  2. If two workers finalize the same draft, then the row lock lets one win, and the other returns the same number.
  3. If an invoice is final, then the database refuses `UPDATE` and `DELETE`, also for its lines and for adding a line. Row triggers do **not** stop `TRUNCATE` (seen locally), so take that right and table ownership away from the app user. Keep "paid" and "sent" in another table.
  4. If something is wrong, then write a credit note with the old number, the old rate and the old customer data, and issue a new invoice if needed.
  5. If credit notes are written, then lock the invoice, limit the sum **per line**, and round the tax over all notes together. Three partial notes of 5 cents at 10% must not become 18 cents for a 17 cent invoice.
  6. If the customer is a German business, then ask whether an e-invoice is needed, create XML and PDF from the same frozen data, validate, and only then send. If validation fails, then do not send, and correct with a new document if the invoice is already final. Better: validate a preview before finalizing. Keep the report.
  7. If an e-invoice is mandatory, then its correction must also be an e-invoice. A link or attachment does not replace required details in the XML.
  8. If a customer asks for account deletion, then invoices stay for the retention period, with limited access, and other data go (own conclusion; ask your adviser about data protection). Delete an invoice only after the minimum period **and** a check for open tax years, audits and One Stop Shop records. Never by a fixed 8-year job alone.
  9. If a refund fails after its credit note was issued, then the final credit note stays. Book the money as still owed to the customer and pay another way. If the credit itself was wrong, then write a new correcting document. VAT in Germany: an agreed refund of money already paid lowers the taxable amount only when it is really paid back, in that period (UStAE 17.1(2)). So do not lower the VAT for a failed refund yet; if you already did, ask your tax adviser how to correct it. See [payments-refunds-disputes-pci](payments-refunds-disputes-pci.md).
- When not to use: If a merchant of record sells to your customers, it issues the invoices; do not give out your own numbers for the same sale. If a billing provider issues everything, do not build a second counter; import its numbers. Do not write your own XRechnung generator without the official validator. For invoices to German authorities, additional rules such as the routing ID (Leitweg-ID) apply and are not covered here.
- Related: [saas-taxes-vat-sales-tax](saas-taxes-vat-sales-tax.md) (which tax goes on the invoice), [subscription-billing-state-machine-dunning-proration](subscription-billing-state-machine-dunning-proration.md), [saas-ledger-double-entry-bookkeeping](saas-ledger-double-entry-bookkeeping.md), [payments-refunds-disputes-pci](payments-refunds-disputes-pci.md) (refund and credit note must match), [idempotency](idempotency.md), [background-jobs-retry-poison-dlq-idempotency](background-jobs-retry-poison-dlq-idempotency.md) (creating and sending files), [saas-data-residency-export-deletion-migration](saas-data-residency-export-deletion-migration.md), [privacy-gdpr-cookies-consent](privacy-gdpr-cookies-consent.md) (says nothing about invoice retention).

## Verify
(a) Static (a search without a hit is `unclear`, not `ok`):
```
# 1 Where does the number come from? Dangerous: max + 1, count + 1, row ID, nextval, serial, random
rg -n -i '\b(big|small)?serial\b|auto_?increment|generated\s+(always|by default)\s+as\s+identity|(max|maximum|count)\([^)]*\)[^;]{0,20}\+\s*1|nextval|invoice.{0,40}(random|uuid|nanoid)|(last|latest|prev(ious)?|max)[\w.?!]*(number|no|num|nr|seq)\b.{0,12}\+\s*1|invoice_?(number|no|num|nr)\w*["'\'']?\s*(=|:|=>)' -g '!**/node_modules/**' -g '!*.lock' .
# 2 Counter: is it locked and in the same transaction as the status?
rg -n -i -A6 'invoice_?(series|counters?|sequences?)|number_?(range|series)|next_?(no|number|invoice)' -g '!**/node_modules/**' .
# 3 Issued invoices, their lines or credit notes changed or deleted in place
rg -n -i '(update|delete\s+from|truncate(\s+table)?)\s+(only\s+)?("?\w+"?\.)?"?(invoice|credit_?note)(s|_?(lines?|items?))?\b|(invoice|credit_?note)\w*(\.objects\b.{0,80})?\.(update|updateMany|update_all|upsert|save|delete|deleteMany|delete_all|destroy|remove)\(|\.(update|delete)\(\s*[\w.]*(invoice|credit_?note)\w*|from\(["'\''](invoice|credit_?note)\w*["'\'']\)\s*\.(update|upsert|delete)\(|on\s+delete\s+cascade|onDelete:\s*["'\'']?cascade|on_delete\s*=\s*(models\.)?CASCADE' -g '!**/node_modules/**' .
# 4 Credit notes: reference, limit, lock
rg -n -i -A6 'credit_?notes?|credit_?for|corrects_?invoice|storno|rechnungskorrektur' -g '!**/node_modules/**' .
# 5 Structured e-invoice and validation
rg -n -i 'x-?rechnung|zugferd|factur-?x|en_?16931|peppol|schematron|kosit' -g '!**/node_modules/**' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Number unique per entity and series in the database? | | | Unique constraint |
| Number given only at finalizing, in the same transaction? | | | Counter row, SQL above |
| Database refuses change and deletion of final invoices? | | | Trigger, revoke TRUNCATE |
| Customer data and rates copied into the invoice? | | | Snapshot columns |
| Credit note names the invoice and is limited per line, with a lock? | | | Foreign key, sum check under lock |
| Lines and credit notes frozen like the invoice? | | | Second trigger, SQL above |
| Files kept for the whole period, XML unchanged, storage in an allowed region? | | | Storage with deletion lock, restore test, region check |
| Deletion job checks more than "8 years"? | | | Hold flag for open tax years and One Stop Shop |
| Structured file validated before sending? | | | Official validator as a job, stop on error |
| Gaps found and explained? | | | Monthly run of the audit below |

(b) Your own data (reads a file only; form of the export at the top of `tests/invoices.py`):
```
python3 tests/invoices.py audit invoices.json
```
It finds double numbers, wrong sums, and credit notes that are negative, credit another credit note, use another tax rate, or exceed the line, the rate, the tax or the total of the invoice. `unclear` are: missing numbers, a series that does not start at 1, an invoice that is not in the export, the same number written in two ways (`A-1`, `A-0001`), and credit without `credit_line` when several lines have the same rate. A positive credit note without a reference looks like an invoice; it is found only if the export has `"type": "credit_note"`. Use one export per legal entity.

(c) Dynamic (local only, test database without other traffic; the run creates customers and invoices):
```
python3 tests/invoices.py selftest
python3 tests/fixtures/invoices_server.py bad 8931     # second terminal; "good" for the fixed version
python3 tests/invoices.py http://127.0.0.1:8931        # add --gaps-allowed if you chose a sequence on purpose
```
The test finalizes 47 invoices with 12 workers in two new series, sends an incomplete one, finalizes one draft eight times in parallel and once more, and tries to change and delete an invoice and a credit note. It credits in parallel and in rounded parts, and checks that valid credit notes get through and refused ones use no number. The selftest finds each of 33 built-in flaws alone. For your own app, provide the routes at the top of the fixture or adapt the paths. `ok` for the e-invoice means only: structured, same number, same amounts, reference present; the currency is not checked. **It is not proof of a valid XRechnung or ZUGFeRD file;** use the KoSIT validator for that.

Coming up: a preview of XRechnung 4.0 is out, the final version is expected in spring 2027; ZUGFeRD 2.6 was published on 2026-12-02. XRechnung 3.0 applies at least until 2027-07-31. Check the versions before you build.

Not verified: the German bookkeeping rules GoBD (page not reachable), the text of EN 16931 (not free to read here), numbering rules outside Germany, the official validator (not run), a real billing provider. The date 2027-06-30 was found only in the ministry's FAQ.

Score (QUALITY.md): 9/10, second independent review (first round 8/10, both 2026-12-28); its remaining small points were fixed afterwards and not reviewed again. One point less: the fixture is a model, the audit needs an export in its own form, and no file was checked with the official validator.
