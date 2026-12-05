# OMD engine pull-request candidate

This artifact contains the Python CLI wheel tested by this CI run. It is
separate from the OMD Home Obsidian plugin. `build-info.json` identifies the
PR head, tested merge commit and run URL. The wheel's `build_revision` must
match `tested_commit`, not necessarily the PR head.

1. In this extracted directory, verify `shasum -a 256 -c SHA256SUMS` on macOS
   (`sha256sum -c SHA256SUMS` on Linux). Every file must report `OK`.
2. Check `python3 --version` (core: Python 3.10+; optional Pillow 13 tools: 3.11+).
   Install Python separately from https://www.python.org/downloads/ if needed.
3. Create a new environment; use a different directory if this one exists:

   ```sh
   python3 -m venv "$HOME/.local/share/omd/pr-test"
   "$HOME/.local/share/omd/pr-test/bin/python" -m pip install ./omd-*.whl
   "$HOME/.local/share/omd/pr-test/bin/omd" --version
   "$HOME/.local/share/omd/pr-test/bin/omd" capabilities --json
   ```

Expect `package_version` to match `build-info.json`, protocol `1`, and
`build_revision` to match its `tested_commit`. Inspect provider readiness before
optional Hosted AI testing; missing, unverified or expired disclosures still
block provider requests. No provider request is made by these checks. Keep API
keys out of bug reports.

Keep a working public installation for basic Capture. For candidate testing,
select this environment's absolute `bin/omd` in OMD Home's Advanced OMD paths
and run Check again. If needed, select its `bin/python` as the Python override.
This core wheel does not install Python, conversion tools, OCR or models.
Use the public installation guide for optional capture tools. To return to your
previous environment, select its verified absolute executable and check again:
https://github.com/omd-local/markdown-everything/blob/main/docs/macos-engine.md

Artifacts expire after 14 days. Use the successful run and PR recorded in this
artifact's `build-info.json`; another run may contain a different build. For
normal installation, use a published Release or Homebrew, not an expiring PR
artifact: https://github.com/omd-local/markdown-everything/releases
Checksums verify the downloaded files' consistency, not a signed release.
