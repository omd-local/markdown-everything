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
   python3 -m venv "$HOME/.local/share/omd/b6-test"
   "$HOME/.local/share/omd/b6-test/bin/python" -m pip install ./omd-0.3.0b6-py3-none-any.whl
   "$HOME/.local/share/omd/b6-test/bin/omd" --version
   "$HOME/.local/share/omd/b6-test/bin/omd" capabilities --json
   ```

Expect version `0.3.0b6`, protocol `1`, and DeepSeek disclosure `ready` while
its independent review remains current (reviewed 2026-11-18; expires 2027-02-16).
Missing, unverified or expired disclosures still block provider requests.
No provider request is made by these checks. Keep API keys out of bug reports.

Keep a working b5 installation for basic Capture. For optional DeepSeek testing,
select this environment's absolute `bin/omd` in OMD Home's Advanced OMD paths
and run Check again. If needed, select its `bin/python` as the Python override.
This core wheel does not install Python, conversion tools, OCR or models.
The guide explains capture tools and how to return to the b5 executable:
https://github.com/omd-local/markdown-everything/blob/agent/public-beta-first-install/docs/macos-engine.md#test-the-b6-deepseek-candidate

Artifacts expire after 14 days. Use the latest successful CI run of Engine
PR #16: https://github.com/omd-local/markdown-everything/pull/16
Checksums verify the downloaded files' consistency, not a signed release.
