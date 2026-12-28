# Report template

Use this structure for every review. Write the report in the user's language. The main part must be readable for an owner who does not write code; keep the detailed check tables after the summary.

## 1. Title and scope

- Project, date or commit, skill commit, read-only or dynamic mode.
- Scope: whole system or a named area, tracked files/folders read, and the main searches run. Name project docs only as hints if you used them; code, config, dependencies, migrations and tests are the evidence.
- Entries selected and why each one applies. For a whole-system review, list every `INDEX.md` entry considered and why each excluded entry does not apply. For a focused review, list the areas left outside scope; do not give an overall score for a subset.

## 2. At a glance (3-5 sentences in everyday language, no jargon)

Explain what the system does, where the largest risk for users, money or data is, and what to do first.

Then show:

- **Score: X/10** with counts: **N gaps, M already met (read/measured), K unclear**.
- **Top 3 fixes** as a numbered list. Each fix names the smallest concrete change and its evidence (`file:line`).

## 3. Architecture diagram (verified from code)

Add one Mermaid `flowchart LR` of the verified request and data flow:

```mermaid
flowchart LR
  C["Clients: app, browser, admin"] --> E["Entry points and checks"]
  E --> S["Main services"]
  S --> D[("Database")]
  S --> Q["Queues and background jobs"]
  S --> X["Third parties"]
  S -.->|"? unclear"| U["Unverified part"]
```

Rules for the diagram:

- Show clients -> entry points -> login, permission and tenant checks -> main services -> data stores, queues and third parties.
- Use short, readable labels in the user's language, not unexplained abbreviations.
- Draw only edges seen in the code. Mark missing or unverified parts with `?`; never present guessed components as fact.
- Show where the biggest gaps sit and add a one-line legend if you use color or symbols.
- Add a second Mermaid `sequenceDiagram` only when the critical flow (payment, webhook, login) becomes clearer with it.

## 4. Risk table ordered by severity

Use Critical, High, Medium, Low. Include every gap and merge duplicates. If a severity has no findings, say so in one line.

| Severity | What can happen? | Finding | Evidence | Smallest fix | Entry |
|---|---|---|---|---|---|
| High | One concrete everyday sentence: who can see or do what, and what harm results | Short name of the gap | `file:line` or measured result | Smallest concrete change | Entry name |

Rules for the table:

- Write the headers in the user's language; in German the second column is "Was kann passieren?". It must be understandable without code knowledge.
- Order rows by severity, then by impact.
- Do not hide gaps in the detailed tables.

## 5. What already works

Short bullets with verified strengths and `file:line` evidence. No vague praise. Only verified code/config behavior counts. If code, config or a verified comment shows a deliberate choice (for example a service not used on purpose), name the evidence and reason; do not present a deliberate choice as a missing implementation without addressing it. Docs or ADRs are not proof on their own.

## 6. Per-entry checks

One table per entry:

| Check | Result | Evidence | Smallest fix |
|---|---|---|---|
| Row from the entry | ok (read/measured), gap or unclear | `file:line` or measured result | Smallest fix |

Every check row from the entry appears with a result. Mark each ok as `read` or `measured`. Cite the entry and its source URL.

## 7. Not checked and limits

List what was not checked and why, for example files or subsystems not read, skipped dynamic tests, live systems, provider dashboards or unclear code paths. Before saying an implementation is missing, name the searches and paths checked and the code/config evidence. Never report `unclear` as ok; the absence of docs is not a gap unless an entry explicitly checks for it.

## 8. Fix verification (only when asked to check fixes)

Adjudicate the earlier findings; do not rerun the whole review. One row per finding:

| Status | Finding | Evidence | Remaining path or missing evidence |
|---|---|---|---|
| Fixed, Partly fixed, Not fixed, Regressed, Declined with reason or Unverifiable | Original finding | `file:line` or checked files/searches | What is still open, or why not fixed |

Rules: Fixed needs evidence that solves the problem; Partly fixed names the uncovered path/input/caller; Not fixed names what was checked; Declined with reason needs a visible reason in code, comment, commit or user message; Unverifiable names missing evidence. Do not add unrelated findings; only a regression caused by this fix belongs under Regressed. List out-of-scope changes separately without judging them.

## 9. Appendix (optional)

Put raw logs, long command output and extra detail here, collapsed if the format allows it.

## Style rules

- Explain every abbreviation and technical term at first use in a few words (for example SSRF, IDOR, rate limit, DLQ, token, install ID). Do not use unexplained acronyms in the summary, diagram or risk table.
- Lead with impact, not tool names.
- Use the same severity for the same finding across the whole report.
- Before saying a component is missing, check code, config, dependencies, migrations and tests across the tracked repository. Absence in one folder or one search term is not proof; use `unclear` when unconfirmed. Doku and ADRs are hints only and must be verified in code.
- Every gap names a concrete trigger (input, condition, order or missing check). Read the whole function/file and its callers; never report an isolated snippet out of context.
- Keep only findings whose cited code directly supports them. A claim contradicted by the code is removed; one that cannot be confirmed is `unclear`, not a gap.
- Never print secret values. Mention a leaked secret only by its location and type.
- Keep raw logs out of the main report.
