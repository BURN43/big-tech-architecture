# Recording architecture decisions (ADR log in the repo)
- Sources:
  1. Michael Nygard, "Documenting Architecture Decisions" (2011-11-15), https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions, read on 2026-12-28. Origin of the idea.
  2. AWS Prescriptive Guidance, "ADR process", https://docs.aws.amazon.com/prescriptive-guidance/latest/architectural-decision-records/adr-process.html, read on 2026-12-28.
  3. Backstage (Spotify), `adr000-template.md` and `adr001-add-adr-log.md`, https://github.com/backstage/backstage/tree/master/docs/architecture-decisions, read on 2026-12-26 (adr001 first 2020-04-29, last changed 2025-06-06). A real, maintained log.
- Problem: Big decisions live only in chats and in people's heads. New people do not know the why. They adopt the decision blindly or reverse it without realizing.
- Core idea (own words): One short file in the repo per decision, one to two pages, numbered consecutively, numbers never reused. Five parts (Nygard): title, context (value-neutral), decision ("We will ..."), status, consequences. The consequences list **all** of them, not just the good ones.
- Immutable: After acceptance the text is no longer rewritten (AWS). If the situation changes, a new ADR is added; the old one stays and is marked as superseded by no. X. This keeps visible what applied when.
- Process (AWS): Status `Proposed`, then `Accepted` or `Rejected`, later possibly `Superseded`. Every ADR has an owner. In the meeting everyone first reads silently for 10 to 15 minutes, then it is discussed. Rejected ones are also kept, with the reason; otherwise the same debate starts again from scratch.
- Risk according to Backstage: People stop writing ADRs and the context is lost. That is why the files sit next to the code and go through the normal review.
- Decision rule: If a decision is expensive to reverse, or someone will ask why it was done this way (database, tenant model, login, queue, hosting, payment provider), write an ADR in the same PR as the change.
- When not to use: Small, easily reversible decisions. An ADR does not replace a description of the current state.
- Unverified: None of the sources measures the benefit with numbers.

**Template**
```markdown
# 12. Tenants in a shared database with RLS
Status: Accepted, 2026-12-28, owner: role or team
Context: What forces us to decide? Which options were there?
Decision: We will ...
Consequences: Good: ... Bad: ... Revisit when: ...
```

**Check in your own code**
```zsh
print -- '# 1 Is there a log?'
rg --files . | rg -i '(^|/)(adrs?|decisions?|architecture-decisions)/'
print -- '# 2 ADRs without a status (every line is a gap)'
rg --files -g '*.md' . | rg -i '(^|/)(adrs?|decisions?|architecture-decisions)/' | rg -v -i '/(adr-?)?(0+-)?(readme|index|template)\.md$' | while read -r f; do rg -q -i '^[#* -]*status' "$f" || print -r -- "$f"; done
print -- '# 3 Do superseded ADRs name their successor?'
rg -n -i 'superseded' -g '*.md' .
print -- '# 4 Does the PR process require an ADR?'
rg -n -i --hidden '\badr\b|architecture decision' -g '!.git' --iglob '*pull_request_template*' --iglob 'CONTRIBUTING*' -g 'AGENTS.md' -g 'CLAUDE.md' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Folder with ADRs present | | search 1 | create `docs/adr/0001-keep-adr-log.md` |
| Tenant model, login, payment, hosting documented | | file names | add one ADR for each, dated honestly as "added retrospectively" |
| Every ADR has a status and also lists bad consequences | | search 2, then read | add them |
| Code contradicts no accepted ADR | | sample: read one ADR against the code | new ADR or change the code |

- No match in search 1 means: ask about the wiki or ticket system; until then `unclear`.
