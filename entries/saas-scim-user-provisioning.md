# SCIM: business customers manage users from their login system, and deactivation takes effect immediately

- Topic: Automatic user management for business customers | Risk: high | Keywords: SCIM, SCIM 2.0, provisioning, deprovisioning, offboarding, Entra ID, Okta, active=false, externalId, SSO, enterprise
- Sources (all read 2026-12-27, in part, own summary):
  1. IETF, RFC 7644 (SCIM protocol): https://www.rfc-editor.org/rfc/rfc7644.txt
  2. Microsoft Entra, building a SCIM endpoint: https://learn.microsoft.com/en-us/entra/identity/app-provisioning/use-scim-to-provision-users-and-groups
  3. Okta, SCIM basics: https://developer.okta.com/docs/concepts/scim/
  4. Okta, SCIM 2.0 reference (read 2026-12-28): https://developer.okta.com/docs/api/openapi/okta-scim/guides/scim-20/

## Summary

- **What is it?** SSO controls **how** someone signs in. SCIM controls **who** has an account. For this, the customer's login system calls a small interface in your app: create, change, deactivate.
- **Deactivation is the core:** When someone leaves the company, Okta sets `active=false`. Okta does not send a `DELETE` for users. **Your app** has to revoke the access.
- **Two paths, both must work:** Apps from the Okta catalog receive the deactivation via `PATCH`, connections the customer created themselves (App Integration Wizard) **always via `PUT`** with the whole user. If you only build `PATCH`, you deactivate nobody there. A user who is only suspended in Okta triggers no message at all.
- **Deactivated is not deleted:** Entra expects that a deactivated user can still be found, otherwise reactivation does not work. After a real `DELETE`, the query must return 404, and the same `userName` may be created again.
- **The tenant comes from the token.** The RFC leaves multi-tenancy open and names deriving it from the authentication as one way. `externalId` is only unique within one tenant.
- **Small things that make or break it:** A duplicate name returns 409 with `uniqueness`. A search without matches returns an empty list, not an error. Entra writes `Add`, `Replace`, `Remove` capitalized, so ignore case.
- **Token:** Entra supports long-lived bearer tokens only for existing and non-gallery apps; new gallery apps need short-lived tokens via OAuth.

## Decision / rationale

- **Rule:** If the product is sold to companies with their own login system, build SSO first and SCIM next. Scope at the start: create, search, change and deactivate users. Add groups only when a customer needs them.
- **On `active=false`, all in one go** (own conclusion, the sources only require revoking access): end sessions and refresh tokens, block personal API keys, hand over the person's scheduled jobs, write to the audit log. Data stays with the tenant.
- **Limit roles** (own conclusion): SCIM must not grant an owner role, and the last owner needs emergency access. Otherwise an error in the customer's system locks everyone out.
- **Treat the token like a master key:** one per tenant, store it only as a hash, allow two valid at the same time for rotation, show the expiry, make it valid only for SCIM paths.
- **Slow down mass deactivation** (own conclusion): If a run suddenly wants to deactivate a large share of the users, alert the customer's admin.
- **When not to use:** Small customers without their own login system. An invitation and a "Sign out everywhere" button are enough there. SSO without SCIM lets existing sessions and API keys of people who have left live on until they expire.
- **Unverified/gap:** Google Workspace and other login systems not read. According to source 2, Entra syncs about every 40 minutes, so a deactivation can take that long. Source 4 gives no time for Okta. That some systems send `active` as the text `"False"` is own knowledge and unverified here; the test checks it anyway, because non-empty text would otherwise count as true.
- Related: [audit-log-sso-and-sessions](audit-log-sso-and-sessions.md), [permissions-roles-and-escalation](permissions-roles-and-escalation.md), [auth-saas-password-mfa-reset-session](auth-saas-password-mfa-reset-session.md)

## Verify

**(a) Static:** in the project folder.

```zsh
print -- '# 1 Is there SCIM, and which paths?'
rg -n -i '/scim|scim/v2|urn:ietf:params:scim' -g '!node_modules' -g '!*.lock' .
print -- '# 2 What happens on deactivation? Sessions and keys must be nearby'
rg -n -i -C 6 'active *(=|:|===) *false|deactivat|deprovision|disableUser' -g '!node_modules' .
rg -n -i 'revoke.*(session|token|key)|delete.*session|invalidate.*session|logoutAll|signOut.*global' -g '!node_modules' .
print -- '# 3 Tenant from the token or from the request?'
rg -n -i 'scim.*(tenant|org)|(tenant|org).*scim' -g '!node_modules' .
print -- '# 4 Capitalized op values and duplicates'
rg -n -i 'Operations|\.op\b|uniqueness' -g '!node_modules' .
print -- '# 5 Is there PUT as well as PATCH? Look in the SCIM files'
rg -n -i '\.(put|patch)\(|function (PUT|PATCH)\b|def (do_)?(put|patch)\b|@(Put|Patch)(Mapping)?\b|methods *= *\[.*(PUT|PATCH)' -g '!node_modules' .
print -- '# 6 Token stored as a hash?'
rg -n -i 'scim_?token' -g '!node_modules' .
```

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| `active=false` ends sessions, refresh tokens, API keys, via `PATCH` **and** `PUT` | | | shared "end access" function |
| Tenant only from the SCIM token | | | filter in every query |
| Deactivated users can still be found, deleted ones return 404 | | | store the status separately |
| 409 `uniqueness`, empty list instead of an error | | | adjust the responses |
| No owner role via SCIM, emergency access exists | | | restrict the role list |
| Token hashed, rotatable, per tenant | | table | allow a second token |
| Every change in the audit log with source "SCIM" | | | add the entry |

**(b) Dynamic, local only:** [tests/saas-scim.py](../tests/saas-scim.py) with [fixture](../tests/fixtures/scim_server.py).

```zsh
python3 tests/saas-scim.py selftest
```

Checked: another tenant (read, list, search, deactivate, change via `PUT`, delete), missing token, duplicates also with different capitalization, search, deactivation via `PATCH` (with and without `path`, capitalized `Replace`, `active` as text) and via `PUT` (also `active` as text), each with the session ending, reactivation, deletion and re-creation, an old session stays invalid even after reactivation, renaming to a name already taken, tenant from the `X-Tenant` header, owner role in six ways. If the server cannot be reached, the test reports `unclear`, not `ok`.

Trial run 2026-12-28: bad 29 of 41 checks as a gap, good 0.

**Not verified dynamically:** other spellings of the owner role, `PATCH` with a filter in `path`, real Entra or Okta, groups, pagination, OAuth for the token, API keys and refresh tokens. Check with a test tenant of the login system before the first customer.

Score per QUALITY.md by independent review: 9/10 (review round 6, 2026-12-28).
