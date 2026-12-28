# Files and uploads: type, size, path, signed URLs, tenant prefix, virus scan
- Topic: Users upload files and retrieve them again (object storage such as S3 or a local directory). Risk: high. Keywords: upload, multer, formidable, presigned, signed-url, s3, bucket, content-type, magic-bytes, path-traversal, ../, virus scan, clamav, sharp, imagemagick, public-bucket, prefix, tenant
- Sources (read on 2026-12-26, only the pages named):
  1. OWASP "File Upload Cheat Sheet", https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html
  2. AWS docs "Sharing objects with presigned URLs" (S3 User Guide), https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html
- Summary (own words):
  - OWASP: Permit extensions through an allowlist (only what the business needs); block lists are weak. Known bypasses: double extension (`.jpg.php`), null byte, alternative extensions (`.phtml`), NTFS streams (reject `:` in the name). Never take the client's `Content-Type` as proof, it is trivial to forge; additionally check the file signature (magic bytes), which on its own can also be bypassed.
  - Generate the file name on the server (UUID), limit its length, restrict characters. Character rules alone do not prevent traversal: also check the finished path. Set a size limit (attacks: huge files, ZIP/XML bombs). Only authorized users may upload.
  - Content: virus scan or sandbox, for PDF/Office CDR (rebuild the file, remove active content). Decode and re-encode images, remove metadata; the library itself processes untrusted input, so keep it up to date and limit formats and resources. ZIP not recommended.
  - Storage location: preferably another host or outside the web root; deliver through a handler (id -> file) instead of a direct path. Configuration files (`.htaccess`) must not be uploadable either.
  - AWS: A signed URL gives time-limited access to exactly one object without changing the bucket policy. Expiry: console 1 minute to 12 hours, SDK/CLI up to 7 days (IAM user). With roles/temporary credentials, the URL expires no later than the credentials (EC2 role typically about 6 hours). The AWS example uses 300 seconds and requires authorizing the signed-in user for the object BEFORE signing; the signature itself does not check application permissions. Whoever has the URL has access (it can be passed on). Server access logs contain the URL including the token and must be protected.
- Decision/rationale: The server decides everything itself (type, size, name, target key), the client only delivers bytes. Retrieval through short-lived signed URLs instead of a public bucket; sign only after a permission check. The key contains the tenant as a prefix (`<tenant>/<uuid>.<ext>`) and is built on the server, never assembled from client input.
- Decision rule: Files tied to users = private bucket + signed URL that expires within minutes (rule of thumb 5 to 15 minutes, my choice, the source only gives the example of 300 s). Public only for deliberately released media (logos), and then do not mix them with user data. For every request, first check `key.startsWith(tenant + "/")` or ownership in the DB, then sign.
- When not to use: Purely public content (marketing images) needs no signature, but still needs type and size checks. Size limit when the browser uploads directly to storage (presigned PUT): whether and how this can be enforced there is NOT stated in the sources read (unverified; for S3, conditions apply to presigned POST, please look it up in the AWS docs). In that case, check size/type on the server after the upload and delete the object before it is released. Virus scan products and image libraries: not compared.

## Verify
- Static (project: TypeScript/Node, Prisma, Next.js, Python):
  - `rg -n "multer|formidable|busboy|formData\(\)|request\.files|UploadFile|FileField|upload" -g "*.{ts,tsx,js,py}" .`: find upload locations; read the type, size and name check for each.
  - `rg -n "getSignedUrl|createPresignedPost|presigned|generate_presigned_url|expiresIn|ExpiresIn|expires=" .`: expiry, and a check before it?
  - `rg -n "originalname|file\.name|filename|req\.files|path\.join\(|os\.path\.join\(" -g "*.{ts,js,py}" .`: client name in the path/key? `..` caught?
  - `rg -n "public-read|ACL|publicAccessBlock|BlockPublicAcls|\"Principal\": \"\*\"" -g "*.{ts,js,py,json,tf,yml}" .`: public bucket?
  - `rg -n "clamav|clamd|virustotal|sharp\(|\.rotate\(\)|withMetadata|Pillow|Image\.open" .`: scan/re-encoding present?
- Result table (fill in, "ok" without evidence = only read):

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Extension allowlist on the server | | file:line | array of allowed extensions, otherwise 415 |
| Magic bytes match the extension (not just Content-Type) | | file:line | library `file-type` / `python-magic` |
| Size limit on the server (body limit and check) | | config `limits`, proxy | `limits: { fileSize }`, 413 |
| Name = UUID, key built on the server, contains the tenant prefix | | file:line | `${tenantId}/${uuid}.${ext}` |
| No `..`/`:`/null byte in the path, target path stays in the base folder | | file:line | `path.resolve` + prefix comparison |
| Signing only after a permission check (owner/tenant) | | file:line | check before `getSignedUrl` |
| Signed URL expiry short (minutes) | | `expiresIn` | set to 300 to 900 |
| Bucket not public | | bucket policy/ACL | Block Public Access on |
| Virus scan or CDR for documents from third parties | | pipeline | ClamAV step, release the file only after it is found clean |
| Images re-encoded, metadata removed | | file:line | `sharp(...).rotate().toBuffer()` |

- Dynamic (local): `python3 tests/uploads.py selftest` starts `tests/fixtures/uploads_server.py` as bad and good and checks: `.php`, wrong magic bytes, 5 KB over the limit, scan marker, traversal `../B/pwn.png`, signed URL for another tenant's prefix, expiry over 15 minutes, extended `exp` without a new signature, expired URL, unsigned access. bad reports 10 gaps, good none. Your own test server with the same contract: `python3 tests/uploads.py http://127.0.0.1:PORT`. Output ends with `RESULT: ok` or `RESULT: gap`. The scan is only simulated with a fixture marker (for real scanners use the harmless EICAR test string, not part of this repo).
- Not checked: real S3 signatures and bucket policies, size enforcement with presigned PUT/POST, image library vulnerabilities, ZIP/XML bombs, delivery headers (`Content-Disposition`, `nosniff`), deletion/retention.
- Self-assessment QUALITY.md: 1 source read 2; 2 core idea with numbers 2 (12 h/7 days/300 s, list of bypasses); 3 rule + when not to use 1 (size limit for direct uploads open, 5 to 15 min own rule of thumb); 4 checks 2; 5 source diversity 1 (OWASP and AWS docs, no company case study) = 8/10.
