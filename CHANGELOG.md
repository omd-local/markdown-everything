# Changelog

All notable changes are documented here. Version numbers follow Semantic
Versioning and Python's beta-version convention.

## 0.3.0b7 - 2026-12-30

### Fixed

- Keep optional local HTML math detection from rejecting input that the existing
  converter accepts. The two known standard-library marked-section parser
  refusals fall back to the unchanged original input, including after partial
  math detection. Conversion still runs once; unrelated parser assertions and
  converter, process-start or output-write failures continue to surface.
- Pin conversion extras and the Homebrew release recipe to the identified
  `13.0.0+omd.1` Pillow source backport of the official fix for
  CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9. Preserve the raw audit reports and public
  Pillow baseline, and require exact source, frozen wheel, installed payload and
  loaded-extension proofs plus the upstream regression and image-format checks.
  This is a temporary downstream build, not an official Pillow release or a
  claim that the raw version-based scan is clean; its review expires on
  2027-01-13 UTC.

### Testing and compatibility

- Require all seven actual source-build targets and both complete conversion
  profiles before the existing dependency-audit and wheel gates pass: Ubuntu x64
  with Python 3.11–3.13; macOS 27 ARM with Python 3.11 and 3.13, explicitly using
  Xcode 27.1/build 27A9275 and SDK 27.0; macOS 26 ARM with Python 3.12; and
  macOS 15 Intel with Python 3.12. These ARM targets replace macOS 15 jobs after
  runner-capacity cancellations. Actual OS, CPU, Python implementation/version,
  ABI and selected toolchain are recorded and checked. This does not establish
  current macOS 15 ARM compatibility for any of these Python versions.
- Protocol v1, enrich-note schema v1 and the dependency-free Python 3.10 core
  remain unchanged; optional document converters require Python 3.11 or newer.
  Existing Home installations need an explicit Engine upgrade and **Check again**;
  updating Home alone does not update Engine dependencies. Native Obsidian
  rendering and general table fidelity remain separate acceptance work.

## 0.3.0b6 - 2026-12-05

### Fixed

- Restore DeepSeek Hosted AI readiness using the independently reviewed
  2026-11-18 API disclosure: context caching is enabled by default, unused
  per-user disk cache usually clears within hours to days, and complete API
  retention and storage-location rules remain unspecified. The consent preview
  makes no zero-retention claim. Per-task consent and disclosure expiry remain
  mandatory before credentials, model validation, or provider requests.
- Protect provider-specific review dates, expiry boundaries, offline readiness,
  and a matching-source DeepSeek consent flow with regression tests. The JSON
  mode and disabled-thinking request behavior already present in b5 is retained.
- Update the separately audited Hugging Face demo to Gradio 6.32.0 and Pillow
  13, resolving the vulnerable Pillow dependency constraint. This does not
  restore the browser UI in the public core package or deploy the demo.

### Testing and compatibility

- Provide an `omd-engine-pr-wheel` artifact on successful pull-request CI, with
  wheel checksums, source identities, and isolated-install instructions. It is
  a Python CLI candidate, installed separately from the Obsidian plugin.
- Use the b6 Release or updated Homebrew formula for Capture and optional
  DeepSeek with OMD Home 0.2.2 or the 0.2.3 candidate. DeepSeek real-account
  acceptance was confirmed by the maintainer on 2026-12-03; credentials, model
  validation and explicit per-request consent remain required.
- Publish the core wheel and source distribution with SHA-256 checksums and
  build information. Check `package_version` and `build_revision` after updating;
  a merged pull request alone does not update an installed executable.
- Protocol v1 and the core's dependency-free installation are unchanged. OCR,
  transcription and local models remain optional; no phone-capture,
  experimental answer-verifier, native app or bundled Python installer is
  included.

## 0.3.0b5 - 2026-11-25

### Added

- Publish the Mac backend interfaces used by OMD Home 0.2.2: OCR and speech
  recognition preferences, capture progress and actual saved-note identity,
  safe Markdown formatting and transcript repair, review-first multilingual
  enrichment, and cited vault answers with local retrieval.
- Support explicit custom ports on loopback Ollama endpoints while rejecting
  remote hosts, URL credentials, non-root paths, queries, fragments, proxies,
  and redirects for local-model operations.
- Keep hosted answers provider-scoped, bounded, and gated by per-request
  consent and current disclosure readiness.

### Fixed

- Preserve the requested Rednote/Xiaohongshu post identity when parsing page
  state, tolerate supported JavaScript state literals, and refuse unrelated
  feed entries instead of saving them as the requested source.
- Preserve the public multiline candidate-evidence validation and safe error
  metadata while integrating newer enrichment and capture behavior.

### Compatibility

- Pair this backend with OMD Home 0.2.2. The older beta-4 recognition/enrichment
  workaround is unnecessary after both components have been updated.
- The CLI and MCP remain protocol v1, with additive capabilities. Existing
  source notes remain ordinary Markdown; model suggestions still require
  explicit review before Apply.
- Browser UI remains deferred and the audited Pillow 13 core distribution is
  retained. Optional transcription, Ollama models, and the Calendar helper
  are installed separately; capture does not require AI.
- DeepSeek remains unavailable under the reviewed disclosure policy. iPhone
  direct capture and experimental answer-verifier/benchmark prototypes are
  outside this coordinated Mac release.

## 0.3.0b4 - 2026-11-02

### Fixed

- Re-reviewed Hosted AI disclosures individually against official policies on
  2026-11-02. OpenAI and Anthropic previews are available with current handling
  summaries; DeepSeek remains unavailable because the reviewed sources do not
  verify applicable downstream API retention.
- Expose stable `disclosure_unavailable` metadata from preparation and execution
  while preserving existing exception types. Missing, expired, or unverified
  disclosures stop before credentials, model validation, or provider requests.

### Added

- Add versioned, local-only Hosted AI disclosure readiness to capabilities,
  alongside package, protocol, and persistent release-commit identity.
- Check review deadlines before release tagging and in weekly CI, failing
  14 days before the inclusive 90-day validity window ends.
- Cover disclosure boundaries, safe errors, and offline preparation with
  deterministic regression tests. See the
  [maintenance guide](docs/provider-disclosure-maintenance.md) for policy evidence.

### Compatibility

- This release ships the core backend for OMD Home, the CLI, and MCP, including
  common document conversion in Homebrew. Browser UI dependencies are excluded
  while the Pillow version required by the security audit is incompatible with
  Gradio's dependency constraints. Browser UI support will return in a later
  release after compatibility and security checks pass.
- `omd-ui` remains a diagnostic command: `--help` succeeds and a launch exits
  with status 2 explaining that the browser UI is deferred. The `ui` extra is
  unavailable, and `all` now includes conversion extras without the browser UI.
- Protocol v1 remains compatible through additive capability fields. OMD Home
  still needs separate readiness preflight and a clear "Nothing was sent" error.
  Capture and local AI behavior are unchanged by this release.

## 0.3.0b3 - 2026-09-15

### Added

- Optional direct OpenAI, Anthropic, and DeepSeek Inbox drafting with explicit
  per-task content previews and consent, bounded requests, and Keychain or
  session-only credentials. Capture and conversion remain independent of AI.
- Vault retrieval and local progress diagnostics with privacy-safe timing history.

- Added the proposal-only `omd enrich-note` engine for validated existing-note
  links, concepts, and vault tags without writing to the vault.
- Added `omd capabilities --json` and the OMD-owned `enrich-note` schema v1
  contract for OMD Home and other machine clients.
- Added Obsidian plugin integration, Phase 2 gap, and Chinese UX acceptance
  guides for capability negotiation, proposal review, and hash-checked Apply.

### Changed

- Inbox review now uses explicit create/keep actions, editable note tags, and a
  single user-selected Markdown source for AI input and Obsidian linking.
- Local Inbox drafting can request a larger bounded Ollama context window while
  the shared local-provider default remains unchanged.

### Fixed

- Accept wrapped Markdown candidate evidence during post-capture enrichment by
  normalizing allowed whitespace while preserving raw size and control-character
  validation. This fixes the request-format rejection reported in issue #6.
- Return an optional safe validation category so clients can explain incompatible
  evidence without exposing source text or retrying deterministic failures.
- Prevented completed Inbox decisions from being replayed or reversed, and
  cleared unsaved item-specific review state when switching items.
- Preserved Markdown whitespace around long polish chunks and fenced code, and
  report the actual model-call count in long-document warnings.
- Detect Zhihu browser-verification pages without treating anti-bot HTML as a
  successfully captured article.
- Kept long vault paths scrollable and corrected API-key contrast and model
  check button overflow in the local UI.

### Security

- Vault catalog and target reads reject hidden paths, traversal, and symlink
  swaps; model-selected IDs are resolved only through the validated catalog.
- Remote Ollama enrichment remains default-deny and requires an explicit CLI
  flag, HTTPS, and source/task/destination-bound authorization.

### Compatibility

- Schema v1 is owned by OMD. Breaking request, response, or I/O changes require
  schema v2 and capability negotiation; additive warnings and event fields may
  extend v1.

## 0.3.0b2 - 2026-07-18

### Added

- Multi-file local UI queue with clearer per-item outcomes and downloadable
  Markdown output.
- Local-memory-aware Ollama model recommendations.
- Transcript language/quality checks and safe raw-output fallbacks.
- Public adapters and recovery paths for Reddit, X, web articles, and podcasts.
- MCP untrusted-content labels and path/network trust boundaries.

### Changed

- Moved public project links, package metadata, and the custom Homebrew tap to
  the `omd-local` GitHub organisation.
- Homebrew packaging now installs and smoke-tests `omd-ui` plus common
  PDF/Office/Web conversion dependencies, while keeping the large,
  Apple-Silicon-specific `mlx-whisper` stack optional.
- The UI is positioned as a local context inbox while retaining the OMD.EXE
  desktop theme.
- Vault notes keep reader-facing metadata concise; detailed trace data stays in
  adjacent `.omd.json` manifests.
- Remote Ollama-compatible endpoints now require explicit CLI opt-in and HTTPS.
- The hosted demo is limited to public webpages and non-sensitive document
  uploads; cookies, vault writes, media transcription, and local-model calls
  remain disabled.

### Security

- Hosted-demo and MCP URL inputs reject non-public network destinations.
- Public-only generic webpage conversion validates redirect destinations before
  handing a local HTML file to MarkItDown.
- Raised security-sensitive UI dependency floors for Gradio, Pillow,
  python-multipart, and Starlette.
- Added CI tests, wheel smoke tests, dependency auditing, and a disclosure
  policy.
