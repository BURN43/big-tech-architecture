# API keys for your customers: shown once, stored as a hash, tied to a tenant, replaceable and really dead after revocation

- Topic: keys that your SaaS issues so that customers can call your API. Not covered: keys that you receive from others, see [secrets-and-configuration](secrets-and-configuration.md). Risk: high. Keywords: api key, personal access token, service key, prefix, checksum, crc32, hash, scopes, restricted key, live, test, ip allow list, rotation, overlap, revocation, last used, secret scanning, offboarding
- Sources (all read 2026-12-28, own summary; sources 1 and 7 show a date, I found none on the other pages):
  1. GitHub Blog, "Behind GitHub's new authentication token formats", published 2021-04-05, updated 2023-05-10, https://github.blog/engineering/platform-security/behind-githubs-new-authentication-token-formats/
  2. GitHub Docs, "Secret scanning partner program", https://docs.github.com/en/code-security/tutorials/secret-scanning-partner-program
  3. GitHub Docs, "Token expiration and revocation", https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/token-expiration-and-revocation, and "Managing your personal access tokens" (in part), https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens
  4. Stripe Docs, "API keys" (in part), https://docs.stripe.com/keys, and "Best practices for managing secret API keys", https://docs.stripe.com/keys-best-practices
  5. AWS IAM, "Update access keys" (in part), https://docs.aws.amazon.com/IAM/latest/UserGuide/id-credentials-access-keys-update.html; "Troubleshoot IAM", only the section on delayed changes, https://docs.aws.amazon.com/IAM/latest/UserGuide/troubleshoot.html; API Gateway `CreateAuthorizer`, only the cache field, https://docs.aws.amazon.com/apigateway/latest/api/API_CreateAuthorizer.html
  6. OWASP Cheat Sheets, only the parts on keys, rotation and audit: REST Security, https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html, and Secrets Management, https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html
  7. NIST SP 800-63B-4, only the section on look-up secrets, page dated 2025-08-26, https://pages.nist.gov/800-63-4/sp800-63b.html
- Not read: OWASP API Security Top 10 (the page did not load), how Stripe or GitHub store keys internally, the partner programs of other code hosts.
- Problem: An API key works without a person, without a second factor and often for years. Typical gaps: the key stands in the database as text, it can do everything, nobody knows whether it is still used, and it lives on after its owner has left.

## Summary

**Creation**
- **Recognisable form:** GitHub uses a short prefix per token type, then `_`. A double click selects the whole token, and `_` is not a Base64 character. GitHub expected 0.5% false positives from the prefix alone (source 1).
- **Checksum:** The last 6 characters hold a CRC32 in Base62. A scanner can sort out fake tokens without asking the database (source 1). A CRC32 is not protection. Anyone can compute it (own note).
- **Enough randomness:** 30 characters from 62 give 178 bits (source 1). Take them from the random generator of the operating system, never from `Math.random`, Python's `random`, a time or a counter.
- **Shown once:** Stripe shows a live key one time and cannot recover it. AWS does the same with the secret part.
- **Only a hash is stored:** NIST demands an approved hash for look-up secrets. Only below 112 bits must it be a salted **password** hash. API keys are not look-up secrets, so using this rule here is an own conclusion: a random 178-bit key cannot be guessed, so one SHA-256 is enough and fast enough for every request. bcrypt or Argon2 would cost time on every call and, with a salt (an extra random value per row that goes into the hash), prevent the search by hash. Also store the first characters, so that people can tell keys apart in the list.

**Rights**
- **Never more than the creator:** A GitHub token can do what its owner can do, limited further by its scopes. It cannot add rights. Check this at creation **and** at each use, because a person can lose a role later.
- **Bound to one tenant:** A fine-grained GitHub token reaches only one user or organization. Owners can demand approval for such tokens. In your app, the tenant comes from the key row, never from a header or the address.
- **Restricted keys:** Stripe separates keys with full access from keys with chosen permissions, for example read-only for disputes.
- **Test and live apart:** Stripe has separate keys and separate data for both, visible in the prefix.
- **Address list:** Stripe can limit keys to IPv4 addresses or ranges. This fits only callers with fixed addresses. Compare the address of the real connection or of your own proxy, not a free `X-Forwarded-For` (own note).
- **Expiry:** GitHub recommends an end date and removes personal tokens that were unused for one year.

**Life and end**
- **Rotation:** Two keys are valid at the same time. In the Stripe Dashboard the old key can live on for up to 7 days. The new one has the same name and permissions. AWS allows two keys per user: create, switch, check "last used", deactivate, wait, delete. Deactivating first leaves a way back.
- **Revocation takes time when you cache:** AWS IAM changes become visible with a delay, partly because of caches. An API Gateway authorizer caches its answer for 300 seconds by default and at most 3600. So a revoked key can live on for that long if nothing empties the cache.
- **Leak:** GitHub scans public repositories and npm packages and sends hits to an endpoint of partners as a JSON list with `token`, `type`, `url`, `source`. The message is signed (ECDSA), and the signature covers the raw body. GitHub advises treating every reported secret as public and compromised. GitHub revokes its own valid tokens when they are pushed to a public repository or gist.
- **People leave:** A personal token of GitHub is tied to its person and becomes inactive when that person loses access. Stripe advises rotating keys when team members who had access leave.
- **Use and limits:** OWASP wants a key on every request, 429 for too many requests, 401 for a missing or invalid key and 403 for a missing right. Keys do not belong in the address, because web server logs record it. Keys alone should not protect very valuable resources.
- **Audit:** OWASP lists creation, rotation, revocation and attempts with expired credentials as events to record.

## Decision / rationale

| Kind of key | Belongs to | Who may create it | When the person leaves |
|---|---|---|---|
| Personal key | person **and** tenant | everyone with the right to create keys, up to the own rights | dies at once |
| Service key | tenant | only an owner or admin | lives on, is marked "rotate now", because the person may know it |

The two kinds and the mark are an own conclusion from sources 3 and 4. With only one kind, you either break the customer's integration or leave a key with a person who has left.

Rules (values marked * are own starting values):
1. If you issue a key, then use `<product>_<live|test>_` + at least 30 random Base62 characters + checksum. Store SHA-256, the first characters, tenant, creator, scopes, mode, end date. Show the key once.
2. If the request names no scope or an unknown one, then answer 400, on creation and on every change. An empty list must never mean "everything".
3. If a key is used, then its rights are its scopes **and**, for a personal key, the current rights of the person. A key never creates, changes or rotates keys.
4. If someone rotates a key, then ask for the overlap: 24 hours* as default, 7 days as maximum, 0 after a leak. Refuse a longer one. The new key inherits scopes, address list and end date. Whoever rotates receives a working key. So a service key is rotated only by an owner or admin, not by its creator after losing that role. A personal key is rotated only by its own person, and only while the current role covers its scopes. An owner may revoke it, but not rotate it: the owner would hold a key in someone else's name*.
5. If you cache the check, then empty the entry on revocation, rotation, role change, removal and tenant deletion, and also set a short lifetime of 60 seconds* or less as a safety net. Check the end date behind the cache. Write the worst case into your docs.
6. If a leak is reported with a valid signature, then revoke at once, tell the owner and write the audit entry. For a customer's live system this can mean an outage, so a customer may choose "notify first" only for read-only keys*.
7. If a key was unused for 90 days*, then warn; after a further period, revoke. Writing "last used" once per minute* and key is enough and spares the database.
8. Limit requests per key **and** in total per tenant. Otherwise ten keys mean ten times the limit. The number of keys per tenant needs an upper limit too. A counter per key ID starts at zero after a rotation, so rotating would reset the limit. Count per key family (the key and its successors), or rely on the limit per tenant*.
9. If a tenant is deleted, then all its keys die first, before the data is deleted. The audit entries stay as long as your deletion rules allow.

- When not to use:
  - Your own browser or mobile app: a secret in there is public. Use the login session.
  - Apps of third parties that act for many of your customers: use OAuth, so that each customer agrees and can withdraw.
  - Movements of money or other very valuable actions: a key alone is not enough. Add a second check, for example an approval or a signed request.
  - Nobody has asked for an API yet: do not build keys as a precaution.
- Alternative, no source read: a keyed hash (HMAC with a secret kept outside the database) instead of SHA-256. It helps if only the database leaks and keys are too short. With long random keys the gain is small, and the secret must be managed (own estimate).
- Related: [permissions-roles-and-escalation](permissions-roles-and-escalation.md), [idor-and-tenant-isolation](idor-and-tenant-isolation.md), [rate-limiting](rate-limiting.md), [audit-log-sso-and-sessions](audit-log-sso-and-sessions.md), [saas-scim-user-provisioning](saas-scim-user-provisioning.md), [credential-rotation-after-incident](credential-rotation-after-incident.md), [saas-data-residency-export-deletion-migration](saas-data-residency-export-deletion-migration.md)

## Verify

**(a) Static:** in the project folder. A search without a hit is `unclear`, never `ok`.

```zsh
print -- '# 1 How are keys made? Math.random, random.choice, a time or a counter are a gap'
rg -n -i '(generate|create|new|issue|mint|make)_?(api|access|secret|customer)*_?(key|token)s?\b|Math\.random|random\.(choice|random|randint)|secrets\.choice|random_bytes|Str::random|mt_rand|uniqid|(key|token)\w*\s*[:=].*(Date\.now|time\.time)|randomBytes|getRandomValues|token_(urlsafe|hex|bytes)|SecureRandom|crypto/rand|nanoid|uuid' -g '!**/node_modules/**' -g '!*.lock' .
print -- '# 2 What does the table hold? A column key, secret, token or value next to no hash column is a gap'
rg -n -i -A12 '(model|class|table|type|interface).{0,30}(api|access)_?(key|token)s?\b' -g '!**/node_modules/**' .
print -- '# 3 Which hash, and is the lookup by hash?'
rg -n -i 'key_?hash|hashed_?(key|token)|token_?hash|createHash|createHmac|hashlib\.|hmac\.new|sha-?256|bcrypt|argon2|Digest::' -g '!**/node_modules/**' -g '!*.lock' .
print -- '# 4 Rights and tenant: from the key row, or from the request?'
rg -n -i 'scopes?\b|permissions?\b|x-(tenant|org|workspace|account)[a-z-]*|allowed_?ips?|ip_?allow_?list|x-forwarded-for' -g '!**/node_modules/**' -g '!*.lock' .
print -- '# 5 Caches in front of the check: how long, and who empties them on revocation?'
rg -n -i '(cache|redis|lru|memo|kv)\w*\b.{0,80}(key|token|auth)|authorizerResultTtl|resultsCacheTtl' -g '!**/node_modules/**' -g '!*.lock' .
rg -n -i -A2 '@?(lru_cache|cached|memoize|unstable_cache)\b' -g '!**/node_modules/**' .
print -- '# 6 Life cycle: end, revocation, overlap, last use'
rg -n -i '(revoked|expires|last_?used|rotated|replaced)_?(at|on|by|date)?\b|grace|overlap' -g '!**/node_modules/**' -g '!*.lock' .
print -- '# 7 Key in the address or in logs'
rg -n -i '(query|params|args|GET)\b\W{0,4}(get)?\W{0,4}(api_?key|access_?token|token|key)\b|[?&](api_?key|access_token)=' -g '!**/node_modules/**' .
rg -n -i '(console|log|logger|logging)\.\w+\(.*(authorization|api_?key|headers|token)|print\(.*(authorization|api_?key|headers)' -g '!**/node_modules/**' .
print -- '# 8 People and tenants that leave: are keys nearby?'
rg -n -i -A8 '(delete|remove|deactivate|disable|suspend|offboard)_?(user|member|tenant|org|organization|workspace|account|customer)' -g '!**/node_modules/**' .
print -- '# 9 Leak reports'
rg -n -i 'secret.?scanning|github-public-key|gitleaks|trufflehog' --hidden -g '!**/node_modules/**' -g '!**/.git/**' .
```

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| Key from a secure generator, at least 112 bits, with prefix and checksum? | | | One function for all keys |
| Only the hash in the table, key shown once, not in logs, audit log or address? | | | Hash column, new keys for everyone, delete the text column |
| Scopes required, unknown and empty ones refused? | | | Check against a fixed list |
| Creation, change and rotation never give more than the person has? Role change takes effect on keys? | | | Intersection at every use |
| Tenant and test or live only from the key row? | | | Filter in every query |
| Rotation with overlap, and does the old key end by itself? | | | Set an end date on the old key |
| Longest time until a revoked key is dead, in seconds? | | measured | Empty the cache on revocation |
| "Last used", end date and creator visible in the list? | | | Three columns |
| Limit per key and per tenant, 429 with `Retry-After`? | | | Counter with the key ID |
| Leak report: signature checked, key revoked, owner told? | | | Endpoint as in source 2 |
| Person removed or tenant deleted: which keys still work? | | `audit` below | Shared "end access" function |

**(b) Dynamic, your own data:** [tests/api-keys.py](../tests/api-keys.py) reads an export of your key table (without keys, only the column with the stored value) and 20 throwaway keys from your generator. The form stands at the top of the script. No network.

```zsh
python3 tests/api-keys.py audit keys.json                  # --checksum none, if your keys have no CRC32 like the fixture
```

It finds: values that are not a hash, active keys of people or tenants that are gone, missing or wildcard scopes, unused keys, a replaced key without an end or with more than 7 days of overlap, too little randomness, no prefix, wrong checksum. A text key that itself looks like a hash (64 hex or 43 Base64 characters) is not noticed. Neither is a weak generator: keys from `random.choice` look as random as real ones. Only search 1 and reading the code show that. Delete the export afterwards.

**(c) Dynamic, local app** with the routes of the [fixture](../tests/fixtures/apikeys_server.py) (contract at its top):

```zsh
python3 tests/api-keys.py selftest
python3 tests/api-keys.py http://127.0.0.1:PORT --max-revoke-seconds 2
```

48 checks. Besides the points of the table: wrong ways to more rights (create, change, rotate, rotate after losing the role, an owner who rotates someone else's personal key, a key that creates, changes or rotates keys), a foreign tenant that lists, reads, changes, rotates or revokes, a rotation that loses the address list or end date or allows a year of overlap, a list that shows a large part of the key, a bypass of the address list with `X-Forwarded-For`, an expiry behind a warm cache, rotation of a revoked key, an unsigned leak report. Missing hooks give `unclear`, not `ok`.

Trial run 2026-12-28: good 0 findings, bad 41 of 48. Each of the 47 built-in flaws was also switched on alone and found under its own name. The `rg` commands ran once against a small made-up sample with TypeScript, Python, PHP and Prisma; each of them had hits.

**Not verified dynamically:** several servers with separate caches, GitHub's real ECDSA signature (the fixture uses an HMAC instead), a weak generator, the limit per tenant and after a rotation, the note to the owner, IPv6 lists, load, real provider systems. Measure the revocation time in staging with all servers running.

Self-rating according to QUALITY.md (by the author): 9/10. An independent review on 2026-12-28 gave 8.5/10, and 9/10 in a second round after the fixes. Source 2, core idea 2, rule and when not to use 2, checks 1.5 (the app test needs the routes of the fixture, the audit an export), variety and age 1.5 (five organisations, but several pages read only in part, and only two sources show a date).
