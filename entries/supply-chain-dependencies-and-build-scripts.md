# Supply chain: package name confusion and tampered build scripts
- Sources (all read 2026-12-26):
  1. Alex Birsan, "Dependency Confusion: How I Hacked Into Apple, Microsoft and Other Companies" (2021-02), https://medium.com/@alex.birsan/dependency-confusion-4a5d60fec610
  2. Codecov, "Bash Uploader Security Update" (2021-04-15, updates until 04-29), https://about.codecov.io/security-update/
  3. OWASP Cheat Sheet "NPM Security" (lockfile, install scripts, dependency confusion), https://cheatsheetseries.owasp.org/cheatsheets/NPM_Security_Cheat_Sheet.html
  4. HN threads (only comment headers read): Birsan https://news.ycombinator.com/item?id=26087064 (1107 points), Codecov https://news.ycombinator.com/item?id=26819983 (198 points)
- Problem: Your build loads code from outside and runs it, often with access to secrets (CI environment variables).
- Core idea (own words): In 2020, Birsan uploaded packages under names that companies use internally but that were publicly free (the names came from `package.json` remnants in public JS files, from GitHub and from forums). For identical names, package managers took the higher version from the public registry; the `preinstall` script ran. Result: over 35 organizations affected, about 75% of the callbacks from npm; bounties included 30,000 USD (Shopify, Apple, PayPal each). Causes: e.g. `pip --extra-index-url` (takes the higher version from both sources) and Artifactory virtual repositories (as of the article). Codecov: From 2021-01-31, an attacker used a key extracted from the Docker image build to replace the "Bash Uploader", which ran in CI, and used `curl` to send `env` and `git remote -v` to a foreign server; 108 time windows until 2021-04-01. It was discovered by a customer who compared the script's checksum. Affected: everything that was in the CI environment. OWASP: `npm ci` (enforce the lockfile), `ignore-scripts=true` with an allowlist, do not pull new versions immediately, scoped names plus `@org:registry` pointing to a private registry, reserve names publicly, trusted publishing.
- Decision rule: if a build fetches a script or package from outside and runs it, then pin the version/checksum, bind internal names to the private registry and keep CI secrets minimal and short-lived (only the job that needs them).
- When not to use: Checksums only help if the reference cannot be changed by the same attacker (own assessment). `ignore-scripts` can break legitimate packages with a build step (e.g. native modules): use an allowlist.
- Unverified: Codecov's root cause analysis ("apr-2021-post-mortem") could not be loaded (DNS error); statements about the cause come from the update text.
- Check in your own code:
  1. Lockfile committed, CI uses `npm ci`/`pnpm install --frozen-lockfile`? (`rg -n --hidden 'npm (install|i)\b|pnpm install|yarn( install)?\b|bun install|pip3? install' -g '**/.github/**' -g '.gitlab-ci.yml' -g '*Dockerfile*' .`)
  2. Internal packages: scope and registry mapping in `.npmrc`? (`cat .npmrc`) Python: `--extra-index-url` anywhere? (`rg -n --hidden 'extra-index-url' -g '!.git' .`)
  3. `curl ... | bash` or `bash <(curl ...)` in CI/Dockerfile? Checksum/version pinned?
  4. GitHub Actions pinned to a commit SHA instead of `@main`/`@v1`? (`rg -n 'uses:' .github/workflows`)
  5. Which secrets does the job that runs foreign code see (check `env` in the CI run)?
  6. Install scripts allowed? `ignore-scripts` set?
