# Privacy basics for a SaaS in the EU: cookies and consent, records, processors, requests, 72-hour breach notice
**Not legal advice.** This is a technical reading of public texts. National law and your case can differ; have a lawyer or data protection officer check the result.

- Topic: GDPR and ePrivacy in the product. Risk: high (fines, complaints, missed deadlines). Keywords: gdpr, eprivacy, cookie banner, consent, reject, withdraw, tracker, localStorage, records of processing, ropa, processor, dpa, sub-processor, dsar, data subject request, breach, 72 hours.
- Sources (all read 2026-12-28):
  - GDPR, Regulation (EU) 2016/679, EUR-Lex, https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0679 (Art. 7, 12, 28, 30, 33, 34, recital 32)
  - ePrivacy Directive 2002/58/EC, consolidated, https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:02002L0058-20091219 (Art. 5(3))
  - Regulation 1182/71 on time limits, https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:31971R1182 (Art. 3)
  - EDPB (the EU data protection board): cookie banner taskforce report, 2023, https://www.edpb.europa.eu/system/files/2023-01/edpb_20230118_report_cookie_banner_taskforce_en.pdf; Guidelines 2/2023 on the scope of Art. 5(3) (read in parts), https://www.edpb.europa.eu/system/files/2024-10/edpb_guidelines_202302_technical_scope_art_53_eprivacydirective_v2_en_0.pdf; Guidelines 9/2022 on breach notification (read in parts), https://www.edpb.europa.eu/system/files/2023-04/edpb_guidelines_202209_personal_data_breach_notification_v2.0_en.pdf
  - CNIL (the French authority): orders on refusing cookies, https://www.cnil.fr/en/refusing-cookies-should-be-easy-accepting-them-cnil-continues-its-action-and-issues-new-orders; FAQ in French, https://www.cnil.fr/fr/cookies-et-autres-traceurs/regles/cookies/FAQ
- Problem: The banner looks right, but trackers already run before the click, or go on after "reject". In the back office, nobody knows which vendors get data, when a request is due, or when the 72 hours began.
- Summary (core idea):
  - **Consent before access.** Art. 5(3) ePrivacy covers storing or reading information on the user's device, not only cookies. Two exceptions: the sole purpose is transmitting a communication, or it is strictly necessary for a service the user explicitly asked for. The EDPB also applies the article to tracking pixels and links and names local storage. A session cookie for a login is the usual example of "necessary"; analytics usually is not. CNIL exempts some audience measurement under strict conditions.
  - **What counts as consent.** Recital 32 GDPR: "Silence, pre-ticked boxes or inactivity should not therefore constitute consent." You must be able to prove it (Art. 7(1)), and "It shall be as easy to withdraw as to give consent." (Art. 7(3)).
  - **Reject as easy as accept.** In the EDPB taskforce, a vast majority of authorities saw a missing reject option on a layer with a consent button as an infringement; a few did not. CNIL reports nearly 90 orders. Its findings: cookies before acceptance, no equally easy refusal, and cookies still set after refusal.
  - **Remember both answers.** CNIL recommends storing refusals as well as consent, and calls 6 months generally good practice.
  - **Records and processors.** The record of processing (Art. 30) lists purposes, people, data, recipients, transfers to third countries, planned deletion times and security measures. Every vendor that processes data for you needs a contract (Art. 28). It may add sub-processors only with your authorization, and must tell you about changes.
  - **Requests by people.** Answer within one month of receipt. Two more months are possible, but the person must hear about it, with reasons, within the first month (Art. 12(3)). Ask for more proof of identity only if you have reasonable doubts (Art. 12(6)).
  - **Breach.** Notify the authority "not later than 72 hours after having become aware of it" where feasible, unless a risk to people is unlikely (Art. 33). The EDPB sees awareness at a "reasonable degree of certainty" that personal data was compromised. A short investigation comes before that. If your processor has the breach, the clock normally starts when it tells you. If the risk is high, tell the people as well (Art. 34). Document every breach, also those you do not report (Art. 33(5)).
  - **Weekends count.** Regulation 1182/71: periods include weekends and holidays. The shift to the next working day does not apply to periods in hours. Example: aware on Friday 20:00 means the 72 hours end on Monday evening. A request of 31 March is due on 30 April.
- Decision: Block by default. Third-party code loads only after a stored choice for its purpose. One list of vendors feeds banner, processor list and record of processing.
- Rule:
  1. If something is stored on or read from the device and is not strictly necessary for what the user asked for, then load it only after consent for that purpose. This includes localStorage, pixels, fonts and videos from other hosts that set identifiers.
  2. If "accept all" is on a layer, then "reject all" is on the same layer with the same number of clicks. No ticked boxes. A permanent link leads to withdrawal.
  3. If consent is refused or withdrawn, then stop the tags, delete your own tracker cookies, and tell vendors where needed. Store time, text version, purposes and choice.
  4. If a new vendor sees personal data, then contract, sub-processors, location and record entry come first, the key in production second.
  5. If a request arrives by any channel, then create a case with the date of receipt and a due date one calendar month later. Send data only to a confirmed account, never to whoever types in an email address.
  6. If an incident may involve personal data, then store "detected", "aware" and "due" as separate times. At 72 hours, send what you know; the law allows information in phases.
  7. Export, deletion and data region are covered in [saas-data-residency-export-deletion-migration](saas-data-residency-export-deletion-migration.md). Do not build them twice.
- When not to use: No banner is needed if you really use only strictly necessary storage; a banner without a choice to make is noise. The record of processing has an exemption for small companies, but as the law reads now it does not apply to processing that is risky, not occasional, or covers special categories; a SaaS with customer accounts will rarely qualify (own assessment). Outside the EU, other rules apply.
- Law in motion (secondary sources only, unverified): the "Digital Omnibus" would change the breach deadline to 96 hours and high-risk cases only, but it is still a proposal, so 72 hours apply ([status overview](https://www.cybertide.eu/library/blog/gdpr-digital-omnibus-status-one-year-on)). A reform that raises the records threshold to companies under 1,000 staff is reported as approved by the Council on 11 December 2026 ([report](https://ppc.land/eu-ministers-clear-gdpr-records-exemption-for-firms-under-1-000-staff/)); I found no official text or start date. Check EUR-Lex before relying on either.
- Related: [security-detection-and-response](security-detection-and-response.md) (finding the incident), [audit-log-sso-and-sessions](audit-log-sso-and-sessions.md) (who saw what), [data-warehouse-event-stream-tenant-deletion](data-warehouse-event-stream-tenant-deletion.md).

## Verify
(a) Static (a search without a hit is `unclear`, not `ok`):
```
# 1 Known trackers and tag managers: is each one behind a consent check?
rg -n -i 'googletagmanager|google-analytics|gtag\(|fbq\(|connect\.facebook|hotjar|clarity\.ms|linkedin.*insight|snap\.licdn|posthog|mixpanel|amplitude|segment\.(com|io)|@vercel/analytics|plausible|matomo' -g '!**/node_modules/**' -g '!*.lock' .
# 2 Everything that writes to the device
rg -n -i 'document\.cookie|cookieStore|cookies\(\)|set[-_]?cookie|\.cookie\(|localStorage|sessionStorage|indexedDB|cookies\.set' -g '!**/node_modules/**' .
# 3 Third-party hosts in markup
rg -n -U -i '<(script|img|iframe|link)\b[^>]*(src|href)=["'\''{`]*(https?:)?//' -g '!**/node_modules/**' .
# 4 Boxes ticked by default in consent code
rg -n -i '\b(defaultChecked|checked)\b' -g '*consent*' -g '*cookie*' -g '*banner*' -g '*Consent*' -g '*Cookie*' -g '*Banner*' .
# 5 Is there a reject path and a withdrawal?
rg -n -i '(reject|decline|deny|refuse).{0,20}(all|cookies?|consent)|only.{0,3}(necessary|essential)|(necessary|essential).{0,3}only|(withdraw|revoke).{0,10}consent' -g '!**/node_modules/**' .
# 6 Deadline logic for breaches and requests
rg -n -i '72\s*\*|hours\s*[=:(]\s*72|(due|deadline).{0,20}(at|date|days|hours)|(subject|privacy|gdpr|dsar?).{0,12}request' -g '!**/node_modules/**' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| First visit: only necessary cookies, no third-party host? | | | Load tags from the consent callback |
| Reject on the same layer, same number of clicks, nothing ticked? | | | Second button next to "accept" |
| After reject and after withdrawal: tags off, tracker cookies gone? | | | Expire cookies on the server, reload the page without tags |
| Link to change the choice on every page? | | | Footer link "Cookie settings" |
| Proof with time, text version, purposes, choice? | | | One table row per choice |
| Every third-party host in the processor list, with contract and sub-processors? | | | List in the repo, compare in CI |
| Record of processing complete, with deletion times and an owner? | | | One row per activity, review twice a year (own value) |
| Requests: receipt date, due date, identity check, reply on file? | | | Ticket type with a computed due date |
| Breach: time of awareness, 72-hour alarm, reachable owner on weekends? | | | Field in the incident form plus on-call duty |
| Breaches without notice also documented, with the reason? | | | Same register, field "why not reported" |

(b) Dynamic. Works against **your own local site** without special routes:
```
python3 tests/privacy-cookies.py pages http://127.0.0.1:3000 --paths=/,/pricing,/login --necessary=session,csrf
```
It visits every page as a new visitor. It reports cookies outside your list, third-party hosts in the HTML, inline tracker starts, ticked boxes (only if the box or an element around it has cookie, consent, gdpr or cmp in its id, class or name), and accept without reject. **Limit:** it does not run JavaScript. If a script draws the banner or loads the tags, the result is `unclear` or too good. Then repeat in a private browser window: developer tools, network and storage tabs, once before the click, once after "reject", once after withdrawal.

Full flow against the bundled example (invented hosts, nothing is loaded from them):
```
python3 tests/fixtures/privacy_cookies_server.py bad 19711 &   python3 tests/privacy-cookies.py http://127.0.0.1:19711   # RESULT: gap
python3 tests/fixtures/privacy_cookies_server.py good 19712 &  python3 tests/privacy-cookies.py http://127.0.0.1:19712   # RESULT: ok
python3 tests/privacy-cookies.py selftest
```
It also covers: reject, consent per purpose, withdrawal, proof, record fields, processor list against real hosts, one-month and 72-hour deadlines over a weekend, breach register. "ok" means these technical points hold, not that you comply with the law.

Not verified: national differences between EU states, button color and wording (judged case by case according to the EDPB), cookies set by JavaScript, mobile apps, transfers to third countries, legal bases other than consent, data protection impact assessments.

Score according to QUALITY.md from an independent review (2026-12-28): 8.5/10. Source 1.5 (pending reforms only from secondary sources), core idea 2, rule/when not to use 2, checks 1 (no JavaScript, reject and withdrawal only with the routes of the fixture), variety 2.
