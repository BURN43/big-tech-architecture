# Authentication in SaaS: password hash, brute force, MFA, passkeys, reset link, enumeration, session fixation
- Topic: Building login and account recovery for a SaaS securely. Risk: high (account takeover). Keywords: argon2id, bcrypt, pbkdf2, salt, brute-force, credential-stuffing, lockout, mfa, totp, passkey, webauthn, magic-link, password-reset, token, enumeration, session-fixation, session-id
- Sources (all read on 2026-12-26, only the pages named):
  1. OWASP Cheat Sheet "Password Storage", https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html
  2. OWASP "Authentication", https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html and "Credential Stuffing Prevention", .../Credential_Stuffing_Prevention_Cheat_Sheet.html
  3. OWASP "Forgot Password", .../Forgot_Password_Cheat_Sheet.html and "Session Management", .../Session_Management_Cheat_Sheet.html
  4. IETF RFC 6238 (TOTP), https://datatracker.ietf.org/doc/html/rfc6238
  5. passkeys.dev "What are passkeys", https://passkeys.dev/docs/intro/what-are-passkeys/ and web.dev "Create a passkey", https://web.dev/articles/passkey-registration
  All sources are standards/guidelines, not a company case study; operator experience (e.g. real credential stuffing incidents) is not documented here.
- Summary (own words):
  - Password hash: slow, salted, never fast SHA-256. OWASP minimum values: Argon2id with 19 MiB memory, 2 iterations, 1 thread; otherwise scrypt N=2^17 (r=8, p=1); bcrypt only for legacy systems, work factor at least 10 and at most 72 bytes of password; PBKDF2-HMAC-SHA256 with at least 600,000 rounds if FIPS is required.
  - Error message, HTTP status and response time must be the same for login, registration and reset, otherwise the form reveals which accounts exist. OWASP advises doing the same amount of computation for an unknown account.
  - The brute-force counter belongs to the account, not just to the IP (distributed attackers). Lockout can be abused as an attack on other people's accounts; OWASP's way out is to keep the reset path open despite the lockout.
  - According to OWASP, MFA is the best single measure against password attacks (it cites a Microsoft analysis: 99.9% of account takeovers; not verified by me). Without MFA, only layered measures remain (limit, CAPTCHA, check against leaked passwords), with metrics for each measure.
  - TOTP (RFC 6238): the same code must not be valid a second time after a successful check (MUST NOT); at most one time step of tolerance (time step typically 30 s), a larger window = a larger attack surface. The brute-force limit also applies to the code.
  - Reset link/magic link: token from cryptographic randomness, single use, with expiry, requests limited per account, do not build the link from the Host header, referrer policy `no-referrer`, invalidate all sessions and open links after success. According to OWASP, a JWT as reset token brings additional risks.
  - Session: new session ID after every privilege change, above all at login (otherwise fixation); at least 64 bits of entropy (OWASP calculation: about 585 years at 10,000 attempts/s and 100,000 sessions), your own IDs with a CSPRNG and 128 bits; no ID in the URL; absolute timeout in addition to the idle timeout (OWASP: 2 to 5 minutes at high risk, 15 to 30 at low risk).
  - Passkeys: the server stores only public keys (breach-resistant), login is phishing-resistant; the challenge comes from the server; `userVerification: "preferred"` can skip the verification (web.dev). These sources do not cover how secure account recovery is: a gap in the source.
- Decision/Rationale: An account is only as secure as its weakest path (login, reset, recovery, session). So the same minimum rules apply to each path: uniform response, limit per account, single-use secrets with expiry.
- Decision rule: Building new = passkeys or password plus MFA, Argon2id (use the framework default, do not build it yourself). Existing system with bcrypt: check the work factor, rehash at the next login. Every reset/magic link: single use + expiry (rule of thumb 15 minutes in my test fixture; the sources give no fixed number).
- When not to use: Pure SSO customers (login sits with the identity provider, see `audit-log-sso-and-sessions`): the password and reset part does not apply, the session part stays. No account lockout after N failures for services where lockouts by third parties cause damage (way out: increasing delay instead of a hard lockout). Unverified: concrete limit values (here 5 failed attempts) are my choice, not a number from a source.

## Verify
- Static (project: TypeScript/Node, Prisma, Next.js, Python):
  - `rg -n "bcrypt|argon2|scrypt|pbkdf2|createHash\(.(md5|sha1|sha256)|hashlib\.(md5|sha)|make_password|check_password" -g "*.{ts,tsx,js,py}" .`: Which hash, which parameters (`saltRounds`, `memoryCost`, `iterations`)?
  - `rg -n "findUnique|findFirst|get_user|User\.objects" -g "*login*" -g "*auth*" -g "*reset*" .` and then read the "user not found" path: early return with a different message or time?
  - `rg -n "rate|limit|lockout|failedAttempts|loginAttempts|throttle|captcha" -g "*.{ts,js,py,prisma}" .`: Counter per account and per IP on the login, MFA and reset endpoints?
  - `rg -n "totp|otplib|speakeasy|pyotp|authenticator|backupCode|webauthn|simplewebauthn|passkey" .`: MFA present? Is a used code stored and rejected? Does the MFA step count failed attempts?
  - `rg -n "resetToken|passwordReset|magic|verificationToken|expiresAt|usedAt|randomBytes|randomUUID|Math\.random|uuid" -g "*.{ts,js,py,prisma}" .`: Token random (no `Math.random`), `expiresAt`, `usedAt`/deletion, is only a hash stored?
  - `rg -n "req\.headers\.host|X-Forwarded-Host|request\.host|NEXT_PUBLIC_APP_URL|baseUrl" .`: Reset link from fixed configuration, not from the Host header?
  - `rg -n "session|cookie|regenerate|getSession|iron-session|next-auth|lucia|req\.session" -g "*.{ts,js,py}" .`: Session ID renewed at login (`regenerate`, create a new session)? Timeouts, `httpOnly`, `secure`, `sameSite`?
- Result table (fill in, "ok" without evidence = only read):

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Password with Argon2id/scrypt/bcrypt(>=10)/PBKDF2(>=600000), salted | | file:line, stored hash prefix | library with default parameters, rehash at login |
| Login, registration, reset: same message, same status, same time | | test `tests/auth-saas.py` | dummy hash for an unknown account, reset always 200 |
| Limit per account (not just IP) for login, MFA, reset | | counter in code/Redis | counter per account, increasing delay |
| MFA present (at least for admins); TOTP code single use | | code or configuration | remember used codes for 2 time steps |
| Reset/magic token random, single use, with expiry, only the hash stored | | schema and handler | add `expiresAt` and `usedAt` |
| After reset: sessions and other open links invalid | | read the handler | `deleteMany` on the user's sessions |
| Reset link not from the Host header, `no-referrer` on the reset page | | `rg` matches, header | fixed base URL |
| Session ID renewed after login; absolute and idle timeout | | handler, cookie options | create a new session at login |
| Passkeys: challenge per operation from the server, RP ID/origin checked, recovery path not weaker | | library, configuration | proven library (e.g. SimpleWebAuthn) |

- Dynamic (local, Python 3): `python3 tests/auth-saas.py selftest` starts `tests/fixtures/auth_saas_server.py` as `bad` and `good` (free ports) and checks 12 points: same response and time for known/unknown account, password hash format, limit for login and TOTP, TOTP code only once, reset token length/single use/expiry/request limit, session fixation. Run 2026-12-26: bad 12 of 12 gap, good 12 of 12 ok. Your own test server: `python3 tests/auth-saas.py http://127.0.0.1:PORT` (needs the endpoints `/login /mfa /reset/request /reset/confirm /session /me` plus the test helpers `/_test/dump|mail|advance`, see fixture). Output ends with `RESULT: ok` or `RESULT: gap`.
- Not checked: passkeys/WebAuthn (static only), real hash strength of Argon2id/bcrypt (the fixture uses PBKDF2, because Python's `hashlib.scrypt` is missing on this Mac), the time difference in the fixture is partly simulated with `sleep`, email delivery, check against leaked passwords, CAPTCHA, device/IP reputation, account recovery, cross-tenant login, real load (credential stuffing spread over many IPs).
- Self-assessment against QUALITY.md: 1 source read 2 (five sources read, numbers from the text), 2 core idea with numbers 2 (Argon2id 19 MiB, 600,000, 64 bits/585 years), 3 rule + when not to use 2, 4 checks 2 (static and dynamic, bad/good differ on 12 of 12), 5 source diversity 1 (OWASP dominates; no company case study, passkey recovery open) = 9/10, honestly closer to 8.5.
