# Security Policy

OMD processes untrusted files, URLs, OCR, transcripts, and web content. Treat
generated Markdown as data, review AI-generated sections, and keep credentials
out of shared logs and bug reports.

## Supported versions

| Version | Security updates |
| --- | --- |
| `0.3.x` beta | Yes |
| `0.2.x` and earlier | No |

Only the newest beta receives security fixes before the first stable release.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting for this repository when it is
available. Include the affected version, entrypoint, reproduction steps,
impact, and the smallest non-sensitive proof of concept that demonstrates the
problem. Do not include cookies, tokens, private documents, internal URLs, or
personal data.

If private reporting is unavailable, open a minimal issue asking for a private
security contact. Do not publish exploit details in a public issue. You can
expect acknowledgement within seven days and a remediation/status update
within fourteen days for a validated report.

## Trust boundaries

- The local UI binds to loopback by default. Do not expose it directly to an
  untrusted network.
- Hosted-demo and MCP URL inputs reject loopback, private, link-local,
  multicast, reserved, and unresolved destinations by default.
- `OMD_MCP_ALLOW_PRIVATE_URLS=1` disables the MCP private-network URL guard.
  Use it only inside a trusted, isolated agent workflow.
- UI model calls are local-only. CLI remote Ollama-compatible endpoints require
  both `--allow-remote-ollama` and HTTPS because source content is sent to that
  endpoint.
- Cookies remain local and must never be attached to a vulnerability report.
- OMD does not bypass paywalls, authentication, access controls, or platform
  restrictions.

Application-level URL checks reduce SSRF risk but are not a replacement for
egress filtering on a public deployment. A hosted service should also block
private/link-local network ranges at the container or network layer.

## Maintainer checks

The engine's [CI workflow](.github/workflows/ci.yml) audits Python dependencies on
pull requests, pushes to `main` and `codex/**`, manual runs, and daily at
**09:17 UTC** (scheduled runs can be delayed by GitHub). Its two independent
profiles cover:

- **Homebrew:** core tooling and the document-conversion dependencies used by the
  Homebrew formula, including the Pillow 13.1.0 security floor.
- **All:** every declared conversion extra (`markitdown`, `reel`, and `all`),
  including `yt-dlp` and their transitive Python dependencies.

Pillow through 13.0.0 is affected by
[CVE-2026-137940](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9).
If the package index has no compatible release, document extras and the
release build must stay blocked. Once a fixed release is available, rerun the
failed PR jobs and check both reports. Scheduled checks run on the default branch.

Each profile resolves a fresh compatible environment, runs `pip check`, and fails
on known vulnerability findings or dependency-resolution/audit-service errors.
Only the editable first-party `omd` package is deliberately excluded from the
third-party advisory lookup; any other skipped dependency fails the coverage
check. JSON reports are retained in Actions artifacts for 14 days when a report
was produced. The stable required check **dependency-audit** succeeds only when
both profile jobs succeed; a failed, cancelled or skipped profile fails that
check. Core tests run independently on Python 3.10–3.13. After both audits
pass, the full suite runs again with Pillow on Python 3.11–3.13. The wheel
requires both test matrices and the aggregate audit. Publishing and community
review remain separate steps.

These scans do not reproduce every already-installed user environment. They do
not audit independently installed `mlx-whisper`/`faster-whisper`, Ollama, system
CLIs such as ffmpeg or Tesseract, or model weights, and they do not download
models. The deferred browser UI is excluded from the core package and audited
separately by [its existing workflow](.github/workflows/deferred-ui-audit.yml).

Before a release, run tests and compile checks:

```bash
python -m pytest -q
python -m compileall -q -x '(^|/)\._' omd tests
```

To reproduce dependency auditing, use a clean virtual environment for **each**
profile; do not install these checks into an existing user environment. Upgrade
the tooling in each environment:

```bash
python -m pip install --upgrade 'pip==26.2.1' setuptools wheel packaging
```

For the Homebrew profile:

```bash
python -m pip install -e '.[audit]' 'markitdown[docx,outlook,pdf,pptx,xls,xlsx]>=0.1.6,<0.2' 'pillow>=13.1.0,<14'
python -m pip check
python -m pip_audit --local --skip-editable --progress-spinner off --format json --output dependency-audit-homebrew.json
```

For all declared conversion extras:

```bash
python -m pip install -e '.[all,audit]'
python -m pip check
python -m pip_audit --local --skip-editable --progress-spinner off --format json --output dependency-audit-all.json
```

Inspect the JSON reports for `skip_reason` entries as well as findings; the only
expected skip is `omd` with reason `distribution marked as editable`. The CI
coverage check also requires `markitdown` and `pillow`, plus `yt-dlp` in the
`all` profile. Green checks describe the advisory database at the time of that
run; later disclosures can make the next scheduled run fail.

Agentic penetration tests such as Strix must use an explicitly authorised
target, telemetry disabled for private work, and a sanitized source snapshot
that excludes `.git`, `.venv`, `.cookies`, `.env`, vaults, logs, and generated
outputs. Start with a quick, non-destructive scan. A tool-generated report is
supplementary evidence, not a substitute for review and regression tests.
