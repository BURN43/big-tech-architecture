# Encryption and key management: fields, backups, rotation (KMS)

- Topic: Encryption of data at rest | Risk: high | Keywords: KMS, envelope encryption, DEK, KEK, AES-GCM, encryption context, key rotation, backup encryption, crypto-shredding
- Sources (all read 2026-12-27, own summary):
  1. OWASP, cryptographic storage: https://cheatsheetseries.owasp.org/cheatsheets/Cryptographic_Storage_Cheat_Sheet.html
  2. OWASP, key management (read in part): https://cheatsheetseries.owasp.org/cheatsheets/Key_Management_Cheat_Sheet.html
  3. Google Cloud, envelope encryption: https://cloud.google.com/kms/docs/envelope-encryption and rotation: https://cloud.google.com/kms/docs/key-rotation
  4. AWS KMS, rotation: https://docs.aws.amazon.com/kms/latest/developerguide/rotate-keys.html
  5. AWS KMS, encryption context: https://docs.aws.amazon.com/kms/latest/developerguide/encrypt_context.html
  6. AWS KMS, deleting keys: https://docs.aws.amazon.com/kms/latest/developerguide/deleting-keys.html

## Summary

- **What does it help against?** Disk encryption only protects against stolen hardware. Against a copied database dump, only encryption in the app helps, provided the key is stored elsewhere. Against a compromised app, neither helps much, because the app is allowed to decrypt.
- **Envelope principle:** A data key (DEK) encrypts the value, and a master key (KEK) in the KMS wraps the DEK. The wrapped DEK is stored next to the data, the KEK never leaves the KMS. Google recommends a new DEK for every write and never the same one for two users.
- **Encryption context:** additional details such as tenant and field, without which unwrapping fails. This way a ciphertext cannot be copied to another customer. The context appears in **plaintext** in the log, so use internal identifiers only.
- **Rotation is often misunderstood:** A new KEK does not re-encrypt old data. AWS automatic rotation runs every 365 days by default and keeps old key material, Google gives 90 days as an example. Against an exposed data key, only **re-encrypting** helps.
- **Rewrapping is not re-encrypting:** One replaces the envelope, the other replaces key and ciphertext.
- **Backups outlive rotation:** Old backups need old key versions. If the version is destroyed, the backup is lost. A lost key means lost data.
- **Deletion is final:** AWS enforces a waiting period of 7 to 30 days, 30 by default. Disable first, watch the usage, then delete.
- **Limit of AES-GCM:** with a random initialization vector, at most 2^32 operations per key. One more reason for short-lived DEKs.
- **Passwords** are hashed, not encrypted. And: what is not stored needs no protection.

## Decision / rationale

| Threat | Minimum measure |
|---|---|
| Hardware stolen | Provider encryption, usually the default |
| Backup or dump gets out | Backup encrypted separately, key in a different account |
| Database read access, SQL injection | Field encryption in the app for a few very sensitive fields (IBAN, tokens for third-party services) |
| Customer demands their own key or provable deletion | own KEK per tenant |

- **Starting recommendation for a small SaaS:** Provider encryption for everything, plus envelope encryption for stored third-party credentials. One KEK per environment, tenant in the context. A separate KEK per tenant only when a contract or deletion duty requires it (own trade-off: cost and outage risk rise).
- **Key exposed, order of steps:** create a new version, switch writes over, **re-encrypt** everything, disable the old version, treat backups from this period as exposed, delete only after the retention period has ended.
- **KMS not reachable:** Reject writes, never store plaintext. Keep the DEK cache short, and clear it on revocation.
- **Separate rights:** The app may encrypt and decrypt, but not delete keys or change policies. The backup account may not decrypt.
- **When not to use:** No field encryption for columns that are searched or sorted. No home-made cryptography, no hard-coded keys. Not as a replacement for tenant separation.
- **Unverified/gap:** Cost per KMS call not checked. Statements about Supabase, Neon or Railway not read: look up their backup encryption in your own contract.
- Related: [secrets-and-configuration](secrets-and-configuration.md), [credential-rotation-after-incident](credential-rotation-after-incident.md), [operations-monitoring-migration-backup](operations-monitoring-migration-backup.md), [forgotten-legacy-systems-and-backups](forgotten-legacy-systems-and-backups.md), [saas-data-residency-export-deletion-migration](saas-data-residency-export-deletion-migration.md)

## Verify

**(a) Static:** in the project folder.

```zsh
print -- '# 1 Insecure methods (ECB, legacy ciphers)'
rg -n -i 'aes[-_](128|192|256)[-_]ecb|MODE_ECB|\b(3des|des3|des[-_](cbc|ede3?|ecb))\b|\brc4\b|createCipher\(' -g '!node_modules' .
print -- '# 2 Hard-coded key or initialization vector'
rg -n -i '(encryption_?key|secret_?key|\biv|nonce) *[:=] *(b?["'\''][A-Za-z0-9+/=_-]{12,}|Buffer\.alloc)' -g '!node_modules' .
print -- '# 3 Where is data encrypted and decrypted, with context?'
rg -n -i 'createCipheriv|AESGCM|GenerateDataKey|EncryptionContext|additionalAuthenticatedData|setAAD' -g '!node_modules' .
print -- '# 4 Keys in environment files (file names only, no values)'
rg -l --hidden --no-ignore -i 'ENCRYPTION_KEY|MASTER_KEY' -g '.env*' -g '!node_modules' .
print -- '# 5 KMS policies: rotation, deletion window, overly broad rights'
rg -n 'enable_key_rotation|rotation_period|deletion_window_in_days|kms:\*|kms:ScheduleKeyDeletion' .
print -- '# 6 Backups: destination and encryption'
rg -n -i 'pg_dump|mysqldump|wal-g|restic|backup' -g '*.sh' -g '*.yml' -g '*.yaml' -g '*.tf' .
```

No match proves nothing: enter `unclear` and look for the place in the code.

| Check | ok / gap / unclear | Evidence (file:line) | Smallest fix |
|---|---|---|---|
| List of sensitive fields with the threat per field | | Data model | create the list, delete what is not needed |
| AES-GCM or equivalent, random initialization vector, one purpose per key | | | the KMS provider's library |
| Context binds tenant and field, without personal data | | | add context, re-encrypt |
| KEK not in the repo, image or backup | | | move it to the KMS |
| The error path writes no plaintext | | | pass the exception on |
| Re-encryption exists and has been practiced | | Script with date | rehearsal on test data |
| Restore practiced with the oldest retained backup | | Log with date | drill, keep key versions |
| Deletion needs a different role, alert on use | | KMS policy | separate the rights |

**(b) Dynamic, local only:** [tests/sec-kms.py](../tests/sec-kms.py) with [model](../tests/fixtures/sec_kms_model.py). **Dependency:** Python package `cryptography`; if it is missing, the test reports `unclear`, not `ok`.

```zsh
python3 tests/sec-kms.py selftest
# your own dump with test data: open value as a control, then the encrypted values
python3 tests/sec-kms.py dump FILE --control=OPEN_TEST_VALUE SECRET_TEST_VALUE
```

Checked: plaintext and keys in the backup, copying between tenants and fields, tampering, rotation, rewrapping versus re-encrypting, restore with a disabled and re-enabled version, revocation despite the cache, KMS outage. Extra: `dump FILE MARKER` searches your own dump for planted test values (raw, hex, Base64, gzip).

Trial run 2026-12-27: bad 15 of 21 checks as a gap, good 0; dump search got 20 of 20 encodings and 16 of 16 file cases right.

**Not verified dynamically:** a real KMS, IAM rules, HSM, behavior under load. The dump search reads only plaintext and gzip. For zip, zstd, xz, bzip2 or `pg_dump -Fc` it reports `unclear`: unpack first. Compressed content that itself appears as hex or Base64 in the dump (`pg_dump` writes binary columns as `\x…`) is not detected: unpack and check such columns separately. `ok` is only given if a deliberately open test value from the same record is found (`--control=VALUE`).

## Addition 2026-12-27: Changing public keys for login tokens (JWKS)
- Sources (read 2026-12-27, in part): IETF RFC 7517, section 4.5 https://www.rfc-editor.org/rfc/rfc7517.txt ; OpenID Connect Core, section 10.1.1 https://openid.net/specs/openid-connect-core-1_0.html ; Auth0 https://auth0.com/docs/get-started/tenant-settings/signing-keys/rotate-signing-keys ; Okta https://developer.okta.com/docs/concepts/key-rotation/
- Core idea: The login service signs tokens with a private key. The matching public keys are in a list (JWKS), each with an identifier `kid`. The token names its `kid`, and the verifier looks it up in the list.
- **Change without an outage:** 1. Publish the new key, do not use it yet. 2. Wait until all caches have it. 3. Sign with it. 4. Leave the old one in the list until the last token signed with it has expired. 5. Remove it. Okta rotates about four times a year and publishes new keys weeks in advance.
- **Emergency (private key exposed):** revoke the old one immediately, everyone affected signs in again. Verifiers with a cache keep trusting it until the cache expires, so keep the lifetime short or be able to clear the cache (last sentence is an own conclusion).
- **Verifier side:** An unknown `kid` triggers **one** reload, otherwise rejection. Throttle reloading, otherwise invented `kid` values cause any number of fetches (own conclusion). Set the address of the list and the algorithms in fixed configuration, never read them from the token (own conclusion). If the list is briefly unreachable, keep verifying with known keys, never let anything through unchecked (own conclusion).
- Trap: With SAML, counterparts often have to enter the new certificate by hand. Contact these customers beforehand. Auth0 advises rotating in the development tenant first.
- When not to use: If only one service issues **and** verifies tokens, sessions in the database are enough, without JWKS.
- Check in your own code:
```zsh
print -- '# 1 Hard-coded public key instead of a list?'
rg -n --hidden 'BEGIN (RSA )?PUBLIC KEY|BEGIN CERTIFICATE|JWT_PUBLIC_KEY' -g '!node_modules' -g '!.git' .
print -- '# 2 List, cache, algorithms'
rg -n -i 'jwks|createRemoteJWKSet|PyJWKClient|cooldownDuration|algorithms *[:=]' -g '!node_modules' .
```
- Not verified: There is no own test for the JWKS change. `sec-kms.py` does not cover it.

Score per QUALITY.md by independent review: 9/10 (review round 4, before the defects named there were fixed). It does not include the JWKS addition.
