# Detecting attacks and responding: alerts from audit log, login and WAF, incident procedure

- Topic: Detection and incident response | Risk: high | Keywords: alert, audit log, credential stuffing, honeytoken, log outage, SIEM, incident commander, forensics, runbook, containment
- Sources (all read 2026-12-27, own summary):
  1. OWASP Top 10:2025, A09 logging and alerting: https://owasp.org/Top10/2025/A09_2025-Security_Logging_and_Alerting_Failures/
  2. OWASP, vocabulary for security events (read in part): https://cheatsheetseries.owasp.org/cheatsheets/Logging_Vocabulary_Cheat_Sheet.html
  3. Cloudflare, Thanksgiving 2023 incident: https://blog.cloudflare.com/thanksgiving-2023-security-incident/
  4. Okta, 2023 root cause report: https://sec.okta.com/articles/2023/11/unauthorized-access-oktas-support-case-management-system-root-cause/
  5. PagerDuty, procedure for security incidents: https://response.pagerduty.com/during/security_incident_response/
  6. Google, Building Secure and Reliable Systems, ch. 17 (read in part): https://google.github.io/building-secure-and-reliable-systems/raw/ch17.html
  7. Cloudflare, Security Events (retention): https://developers.cloudflare.com/waf/analytics/security-events/
  8. NIST SP 800-61r3 (only the abstract read): https://csrc.nist.gov/pubs/sp/800/61/r3/final

## Summary

- **Logging is not detecting:** OWASP lists the topic in 9th place. Typical mistakes: failed logins are missing, nobody receives the alert, logs exist only on the affected server, too many false alarms, no response plan.
- **What fast detection achieves (Cloudflare 2023):** group change at 15:58, alert at 16:00, security team on it at 16:12, account deactivated at 16:35. A rule on **permission changes** produced the hit.
- **What went wrong before that:** 1 token and 3 service accounts had not been rotated after the Okta incident because they were believed to be unused. Afterwards, more than 5,000 credentials were rotated and 4,893 systems examined.
- **Blind spots (Okta 2023):** For 14 days, downloads went unnoticed because a second path to the same file wrote a different event. Rules must target the effect ("file read"), not a button.
- **Honeytokens:** planted fake credentials that nobody uses legitimately. Almost no false alarms, little effort.
- **Silence is a signal:** If a log source stops, that is an alert in itself. OWASP also calls for an append-only log and for encoding against forged lines.
- **The WAF view is not an archive:** Security Events only shows requests that were acted on and, depending on the plan, at most 31 days; the Free plan only shows samples. If you want to investigate later, you must keep your own logs.
- **Roles in an incident:** one person leads (incident commander), others investigate, fix and communicate. PagerDuty advises: when in doubt, trigger it.
- **Preserve traces:** take the affected instance off the network, do not delete it. Save a read-only copy, with a checksum. Do not sign in to compromised servers with admin credentials. Coordinate over a separate channel.

## Decision / rationale

**Starter set of alerts.** The thresholds are own starting values; tune them to normal operation.

| Rule | Trigger | Severity | First action |
|---|---|---|---|
| Honeytoken used | 1 time | critical | lock down where it was found, clarify the scope |
| Decommissioned account used | 1 time | critical | lock it, rotate everything related |
| Audit log switched off | 1 time | critical | switch it on, document the gap |
| Mass export | over 10,000 records per hour, unplanned | critical | end the session, measure the outflow |
| Admin role, MFA off, emergency access, token reuse | 1 time | high | check against a ticket or the owner |
| One IP, many accounts | from 10 accounts in 10 minutes | high | throttle the IP, check hits |
| Distributed login wave | from 50 accounts in 10 minutes | high | tighten the bot check |
| Success after failed attempts | from 5 failures | high | revoke sessions |
| Sensitive hit after WAF blocks | from 20 blocks of the same IP | high | look for the hole in the code |
| Log source silent | 15 minutes | high | check the log path |
| One account, many failures | from 10 in 10 minutes | medium | throttle the account, do not lock it permanently |

**Incident procedure:**

1. **Declare:** Name a lead, open a dedicated channel, start a timeline.
2. **Is data flowing out right now?** Yes: stop it immediately (sessions, tokens, account). No: briefly clarify the scope, then close all paths **at the same time**. PagerDuty stresses stopping quickly, Google warns against locking things reflexively because it tips off the attacker. This rule combines both and is an own conclusion.
3. **Preserve:** Copies and logs, before anything is rebuilt.
4. **Close:** Fix the entry point, rotate **all** reachable credentials, including the "unused" ones.
5. **Scope:** which tenants, which data, which period. If a log is missing, write "unknown", not "not affected".
6. **Notify:** Communication through one person. Get legal advice on reporting duties and deadlines.
7. **Follow up:** a new rule for whatever was not detected, with a test.

- **When not to use:** No large SIEM for a small team before the eleven rules are running. No alert without a recipient and an action: make it a report only. No automatic lockout of whole tenants, that would be a tool for attackers.
- **Unverified/gap:** All thresholds are own starting values. The often-cited time to discovery (OWASP quotes about 200 days from IBM/Ponemon) was not checked against the original study. Legal reporting deadlines not checked.
- Related: [audit-log-sso-and-sessions](audit-log-sso-and-sessions.md), [observability-logs-ids-metrics-traces](observability-logs-ids-metrics-traces.md), [credential-rotation-after-incident](credential-rotation-after-incident.md), [security-support-access-and-break-glass](security-support-access-and-break-glass.md), [security-edge-cloudflare](security-edge-cloudflare.md)

## Verify

**(a) Static:** in the project folder.

```zsh
print -- '# 1 Are the important events written at all?'
rg -n -i 'login_?fail|authn_|authz_|role_?(changed|granted)|mfa_?(disabled|removed)|permission.*chang|data_?export' -g '!node_modules' .
print -- '# 2 Are there rules and recipients in the repo?'
rg -n -i 'alert|pagerduty|opsgenie|notification_channel|contact_point' -g '*.yml' -g '*.yaml' -g '*.tf' -g '*.json' -g '!node_modules' -g '!package-lock.json' .
print -- '# 3 Runbook with roles and contacts?'
rg --files . | rg -i 'runbook|incident|security\.md'
print -- '# 4 Secrets or raw input in logs?'
rg -n -i '(log|logger|console)\.\w+\(.*(password|token|authorization|cookie|req\.body)' -g '!node_modules' .
print -- '# 5 Honeytoken planned?'
rg -n -i 'honey.?token|canary.?token' .
```

No match proves nothing: enter `unclear` and look for the place in the code.

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Eleven starter rules present or left out with a reason | | alert configuration | start with the rules triggered by a single event |
| Every rule has a severity, recipient, first action | | | add them or turn it into a report |
| Every path to the same data writes the same event | | data layer | log there, not in the UI |
| Logs are stored outside the affected system, append-only | | log destination, permissions | separate account |
| Silence of a source triggers an alert | | | heartbeat rule |
| A test alert reached a human in the last 90 days (own starting value) | | date | exercise |
| All sessions and tokens of an account can be revoked in one step | | function, test | build a command |
| Retention longer than the WAF view | | log setting | own export |

**(b) Dynamic, local only:** [tests/sec-detection.py](../tests/sec-detection.py) with [sample rules](../tests/fixtures/sec_detection_rules.py).

```zsh
python3 tests/sec-detection.py selftest
```

The test replays 13 attacks and expects **exactly one** alert for each, with severity, recipient and action. Nine normal flows must stay silent. In addition: alert flood, silent source, forged log line. Your own events: `file EVENTS.jsonl` (for the fields see the header of the rules file).

Trial run 2026-12-27: bad 19 of 26 checks as a gap, good 0. The `file` part reports `unclear` (exit 2) if event names, required fields or the time unit do not match.

**Not verified dynamically:** delivery to real recipients, real log volumes, slow attacks below the thresholds (e.g. one attempt per hour), the incident procedure. The latter can only be checked through an exercise.

Score per QUALITY.md by independent review: 9/10 (review round 4, before the defects named there were fixed).
