# Leaking source code and secrets through source maps and published packages
- Sources (all read 2026-12-26):
  1. Michal Szorad, "Source-maps could be revealing your private project files" (2019-09-18, Medium/Level Up Coding), https://medium.com/gitconnected/automatically-generated-source-maps-could-be-revealing-your-private-projects-files-17b2d13d7da4
  2. Alex Kim, "The Claude Code Source Leak" (2026-03-31), https://alex000kim.com/posts/2026-03-31-claude-code-source-leak/ (description of the incident by a third party)
  3. OWASP Cheat Sheet "NPM Security", section 1 "Avoid publishing secrets to the npm registry", https://cheatsheetseries.owasp.org/cheatsheets/NPM_Security_Cheat_Sheet.html
  4. HN thread on the incident (2095 points, 1022 comments; comments on the cause not found, only the frame read), https://news.ycombinator.com/item?id=47584540
- Problem: Production builds generate `.js.map` files. If they are public or in the package, the original source code (including comments, internal paths, feature flags) can be read.
- Core idea (own words): A source map is a JSON file with `sources` (file names) and `sourcesContent` (complete file content). Pointer in the bundle: `//# sourceMappingURL=...`. Szorad: bundlers create them as a by-product next to the bundles; do not delete them (useful for error analysis), but do not serve them publicly. The 2026 case: according to Alex Kim, Anthropic shipped a `.map` in the npm package of Claude Code; the package was withdrawn, but by then the code had already been mirrored. Among other things, unreleased feature flags were read from it. OWASP: `.gitignore` and `.npmignore` are separate; if `.npmignore` exists, only that one applies. The safe way is an allowlist (`files` in package.json) and `npm publish --dry-run` before publishing.
- Decision rule: if you publish a package or serve static files, then use an allowlist instead of an exclusion list, and check in the release build which files are actually included. Send maps only to the error tool (private upload) or nowhere.
- When not to use: In open source projects, maps are wanted (Szorad: learning value). What must never be in source code (keys) does not become safe by hiding the maps: secrets never belong in the frontend bundle.
- Unverified: The specific technical cause of the Anthropic incident (which build setting) was not documented in any source read; Alex Kim's statements about the content are that author's interpretation.
- Check in your own code:
  1. Production build: does it generate maps? (`rg -n --hidden -e sourcemap -e productionSourceMap -e productionBrowserSourceMaps -e devtool -e GENERATE_SOURCEMAP -g '*.config.*' -g package.json -g '.env*' .`)
  2. Public files: does `curl -sI https://<domain>/<bundle>.js.map` return 404? Check the last line of the bundles for `sourceMappingURL`.
  3. Published packages: `files` field present in package.json? Does `npm pack --dry-run` show only what is wanted?
  4. No `.env`/key in the bundle: `rg -l --no-ignore --hidden 'sk_live|AKIA|BEGIN [A-Z ]*PRIVATE KEY|gh[pousr]_|sk-(proj|ant)|postgres(ql)?://[^ ]+:[^ ]+@' -g '**/{.next,dist,build,out,public}/**' -g '!node_modules' .`
  5. `.npmignore` and `.gitignore` not contradictory?
