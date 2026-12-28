# Support and emergency access: time-limited, justified, logged

- Topic: Internal access to customer data | Risk: high | Keywords: support access, impersonation, just-in-time, two-person rule, break-glass, emergency account, Customer Lockbox, HAR file, zero standing privileges
- Sources (all read 2026-12-27, own summary):
  1. Okta, root cause report on the support incident: https://sec.okta.com/articles/2023/11/unauthorized-access-oktas-support-case-management-system-root-cause/
  2. Cloudflare (affected customer) on the same incident: https://blog.cloudflare.com/how-cloudflare-mitigated-yet-another-okta-compromise/
  3. Google, Building Secure and Reliable Systems, ch. 5 (read in part): https://google.github.io/building-secure-and-reliable-systems/raw/ch05.html
  4. Microsoft, emergency access accounts: https://learn.microsoft.com/en-us/entra/identity/role-based-access-control/security-emergency-access
  5. Microsoft, Customer Lockbox: https://learn.microsoft.com/en-us/azure/security/fundamentals/customer-lockbox-overview

## Summary

- **Why high:** Support access sees all customers. Whoever takes it over no longer needs a hole in the app.
- **Documented case, Okta 2023:** From 28 September to 17 October, someone accessed support files of 134 customers (under 1%). Some HAR files (browser recordings) contained valid session tokens, and 5 sessions were hijacked.
- **Two causes behind it:** A service account whose password was saved in a private browser profile. And a blind spot: for 14 days the downloads went unnoticed, because a different path in the interface wrote a different log event.
- **The customer noticed first:** Cloudflare detected the attack more than 24 hours before Okta's notification and calls for hardware keys at support providers too.
- **No standing access:** Rights are created only on request, for one person, one tenant, one scope and one time limit. After that they expire by themselves.
- **Two people:** According to Google, nobody should be able to reach user data alone. The approval only counts if the second person has enough context and can really say no.
- **Small functions instead of a console:** A free shell cannot be reviewed in a meaningful way. Narrow support actions such as "resend invoice" are better.
- **Involve the customer:** With Microsoft Lockbox, the customer approves. Open requests expire after 4 days, and access ends after the stated duration.
- **Emergency access (break-glass):** a path that works even when the login is down. Microsoft advises at least 2 emergency accounts, a different sign-in method than for normal admins, an alert on every sign-in and a drill at least every 90 days. Frequent use shows that a normal function is missing.

## Decision / rationale

| Case | Approval | Time limit (own starting value) | Scope |
|---|---|---|---|
| Metadata only (plan, status, error ID) | none, but logged | session | read |
| View customer data | second person **or** customer | 30 to 60 minutes | one tenant, read |
| Change something on behalf of the customer | customer agrees | 30 minutes | single action |
| Export, password, MFA, roles | never through support access | not applicable | separate process |
| Emergency, login broken | none in advance, alert immediately, review on the next working day | 30 minutes | what is needed |

- **Impersonation (view as customer):** only with two identities in the log (the real person and the displayed account), a visible notice and no sensitive actions.
- **One-person company:** A two-person rule is impossible. Substitute: the customer approves, short time limit, notification to the customer, immutable log outside your own database (own conclusion).
- **HAR files:** clean them on upload, with an allowlist instead of searching for known secrets, and keep them only briefly.
- **When not to use:** No approval chain for data without personal references. No emergency account as an everyday shortcut. No exemption from access rules for normal admins, only for the emergency accounts.
- **Unverified/gap:** The time limits in the table are own starting values. Legal requirements (e.g. data processing on behalf of customers) were not checked.
- Related: [audit-log-sso-and-sessions](audit-log-sso-and-sessions.md), [permissions-roles-and-escalation](permissions-roles-and-escalation.md), [saas-multitenancy](saas-multitenancy.md), [security-detection-and-response](security-detection-and-response.md), [credential-rotation-after-incident](credential-rotation-after-incident.md)

## Verify

**(a) Static:** in the project folder.

```zsh
print -- '# 1 Where does the code act as another user?'
rg -n -i 'impersonat|login_?as|act_?as|sudo_?user|on_?behalf_?of|view_?as' -g '!node_modules' .
print -- '# 2 Blanket internal rights'
rg -n -i 'is_?(super_?)?admin|is_?staff|superuser|internal_?user|service_role|bypassrls' -g '!node_modules' .
print -- '# 3 Time limit, reason, approval present?'
rg -n -i 'expires_?at|valid_?until|approved_?by|reason|justification|ticket_?id' -g '*.sql' -g '*.prisma' -g '*.ts' -g '*.py' -g '!node_modules' .
print -- '# 4 Emergency path described and practiced?'
rg -n -i 'break.?glass|emergency.?access' .
print -- '# 5 HAR and support attachments'
rg -n -i '\.har\b|har_?file|support.*(upload|attachment)' -g '!node_modules' .
```

No match proves nothing: enter `unclear` and look for the place in the code.

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Support has no standing access to customer data | | Role table, database roles | revoke the role, introduce requests |
| A request requires reason, ticket, tenant, scope, time limit with an upper bound | | | mandatory fields on the server side |
| Approval by another person or the customer, on the server side | | | compare requester with approver |
| Expiry is checked on **every** request | | | time comparison in the permission check |
| Every read access is in the audit log with the real person, whichever path was used | | | put logging at the data layer |
| The customer sees accesses and can end them | | | view and button |
| Support staff and service accounts use phishing-resistant sign-in | | Login service | FIDO2, service account without a password |
| Emergency accounts: at least 2, alert, last drill less than 90 days ago | | Runbook with date | record the drill |
| Attachments are cleaned and deleted | | | cleaning on upload |

**(b) Dynamic, local only:** [tests/sec-support.py](../tests/sec-support.py) with [fixture](../tests/fixtures/sec_support_server.py). The fixture's clock can be adjusted, so the test does not wait.

```zsh
python3 tests/sec-support.py selftest
```

Checked: incomplete requests, self-approval, another tenant, another person, writing with a read approval, expiry to the second, ending by the customer, outdated request, emergency path with alert and expiry, deleting the log, customer view, tokens in HAR files.

Trial run 2026-12-27: bad 29 of 45 checks as a gap, good 0.

**Not verified dynamically:** real sign-in (the fixture trusts a test header), emergency accounts at the login provider, direct database access that bypasses the support tool.

Score per QUALITY.md by independent review: 9.5/10 (review round 4, before the defects named there were fixed).
