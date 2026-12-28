# Forgotten legacy systems, backups and code repos as an entry point
- Sources (all read on 2026-12-26):
  1. Sentry, "Security incident (June 12 2016)" (David Cramer, 2016-06-14), https://blog.sentry.io/2016/06/14/security-incident-june-12-2016
  2. BrowserStack, "Security Incident Report, November 2014" (original notice 2014-11-10), https://www.browserstack.com/attack-and-downtime-on-9-November
  3. Bitly, "More Detail" (Rob Platzer, 2014-05-09; archive copy, the original URL returned 404), https://web.archive.org/web/2014/http://blog.bitly.com/post/85260908544/more-detail
  4. Where all three were found: GitHub collection danluu/post-mortems (README read via `gh api`)
- Problem: It is not the main server that gets cracked but a side issue: an old prototype machine, a backup bucket, a source code account. That is where keys to production lie.
- Core idea (own words): BrowserStack 2014: An unused prototype server, running since before 2012 without the Shellshock patch, held AWS keys. With them the attacker created an IAM user, started an instance, attached a backup volume (containing the database password) and opened the DB firewall for their IP. It was noticed because the copying locked a table and a monitoring alert fired. Damage: part of the user data (email, bcrypt hashes), one mail to under 1% (about 5,000) of the users; AWS CloudTrail showed that nothing else happened. Sentry 2016: Two contradictory policies applied to the backup bucket; one allowed access to any authenticated AWS account, so anyone who knew the bucket name could get in. Timeline: report 10:13, confirmed 10:20, access revoked, SSO credentials rotated by 11:14, bucket names made unguessable, backups pre-encrypted from 16:49; result after review: no access by third parties. Bitly 2014: Credentials for the external backup storage were in the hosted source code repo; an employee account there was used by someone else; the anomaly was unusual traffic at the backup storage. Afterwards: 2FA on all third-party services, everything rotated, detailed logging on the backup storage, credentials encrypted with GPG. Common denominator: a secret in an overlooked place plus missing limits on permissions.
- Decision rule: if a system is no longer needed, shut it down and revoke the keys in it (do not just leave it lying around); encrypt backups and do not make them reachable publicly or for all signed-in users; never keep production keys in repos, protect repo access with 2FA; log access to backups and alert on anomalies.
- When not to use: Old machines with historical value need isolation instead of deletion, but without production keys. Pre-encryption does not replace limits on permissions (key management remains a problem, own assessment).
- Unverified: All numbers and statements that no data leaked are self-reported by the companies; the reports are 10 to 12 years old, details of today's cloud defaults (e.g. S3 Block Public Access) are not evidenced here.
- Check in your own code / operations:
  1. Are there servers, functions, test deployments without an owner or usage? Do they contain keys? (Cloud console: instances, functions, buckets with "last activity")
  2. Buckets/backups: public or open to all signed-in users? (`aws s3api get-bucket-acl|get-public-access-block|get-bucket-policy-status`)
  3. Backups encrypted, access logged, alert on unusual retrieval?
  4. Repos: keys in the history? (`gitleaks git --log-opts="--all" .`), 2FA enforced for all members?
  5. Cloud access log (CloudTrail or similar) active and kept long enough to prove the scope?
  6. Unpatched legacy systems on the network: inventory plus patch status?

## Addendum 2026-12-27: Going back to a point in time (point-in-time recovery, PITR)
- Sources (read on 2026-12-27, in part): PostgreSQL, Continuous Archiving https://www.postgresql.org/docs/current/continuous-archiving.html ; AWS RDS, restoring to a point in time https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html
- Problem: At 14:03 someone accidentally deletes a table. With a nightly dump, half the day is gone.
- Core idea: base backup plus an **unbroken** chain of change logs (WAL). With these, any point in time since the base backup can be restored, so also 14:02. If a piece of the chain is missing, the path ends there. `pg_dump` alone is not enough for this.
- Limits: It is always the **whole** database server that comes back, not a single tenant and not a single table. RDS restores into a **new** instance and uploads logs every 5 minutes: the last minutes may be missing. Set the network and parameter settings of the new instance yourself.
- Decision rule: PITR for every database where losing more than a few minutes hurts. Procedure after an accidental deletion: determine the point in time, restore **alongside**, copy back only the missing data, never overwrite the running database (last part own conclusion). Then apply deletion requests again, otherwise deleted people come back (own conclusion).
- When not to use: PITR does not replace a separate backup in another account. Whoever takes over the account deletes both (own conclusion).
- Check in your own operations:
```zsh
print -- '# 1 PITR switched on, how far back?'
rg -n -i 'backup_retention_period|point_in_time|archive_(mode|command|timeout)|wal-g|pgbackrest|barman' -g '!node_modules' .
print -- '# 2 Only a nightly dump?'
rg -n -i --hidden 'pg_dump' -g '!node_modules' -g '!.git' .
```
  1. When did you last restore to a point in time, and how long did it take? 2. Is there an alert when the last restorable point in time (RDS: `LatestRestorableTime`) stops moving or archiving fails (`pg_stat_archiver`)?
- Not checked: no real restore performed; Neon, Supabase and Railway not read. General backup operations: [operations-monitoring-migration-backup](operations-monitoring-migration-backup.md).
