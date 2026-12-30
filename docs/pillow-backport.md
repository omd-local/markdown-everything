# Temporary Pillow security backport

OMD's GitHub-distributed conversion extras use an explicitly identified downstream
Pillow build, `13.0.0+omd.1`. The dependency-free OMD core still supports Python
3.10; conversion extras require Python 3.11 or newer.

This is not an official Pillow release. It applies the exact upstream fix
[`f1d7ae17507a9131ee5f7599dd045a6ef4d40e08`](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08)
for [CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
to the official Pillow 13.0.0 source archive. The only additional changes
synchronize the downstream version in the runtime and source-distribution
metadata. The original Pillow copyright and MIT-CMU license remain in the source.

## Sources and installation

The reviewed source URLs, hashes, patch identity, allowed changes, downstream
archive hash and review expiry are in
[`packaging/pillow-backport/manifest.json`](../packaging/pillow-backport/manifest.json).
The source archive is distributed as a dedicated GitHub dependency prerelease;
it is separate from OMD releases. Published assets must never be overwritten.
Every supported converter installation must pin that archive with its SHA-256.
An unavailable or mismatching asset must fail installation rather than fall back
to ordinary unpatched Pillow.

This channel uses GitHub Releases and Homebrew. PEP 440 local versions cannot be
published on PyPI, and direct URL dependency metadata is unsuitable for a public
PyPI upload of OMD. Do not publish this candidate there. See the
[version specification](https://packaging.python.org/en/latest/specifications/version-specifiers/#local-version-identifiers).

Source installation requires a C compiler, Python development headers and Pillow's
native image-library build prerequisites. These are build prerequisites for the
existing dependency, not additional OMD core features. See
[Pillow's source-build guide](https://pillow.readthedocs.io/en/stable/installation/building-from-source.html).
The CI evidence records the actual OS, CPU, Python ABI, codec support and wheel
tags. It establishes only those tested targets; source distribution alone does
not prove all operating systems or architectures work.

The seven required source-build targets are Ubuntu x64/Python 3.11–3.13,
macOS 27 ARM/Python 3.11 (`xcode-27`), macOS 15 ARM/Python 3.13,
macOS 26 ARM/Python 3.12, and macOS 15 Intel/Python 3.12. Earlier macOS 15
ARM allocations and bounded retries failed before executing any step. A later
`xcode-27`/Python 3.13 allocation and its one retry also failed without a runner;
only that target is moved back to macOS 15 ARM. Those capacity failures remain
failed historical records. Replacement targets must complete the same source,
installed-binary, regression and codec checks; all seven targets and both
production profiles still block the existing required audit gate until they
actually pass.

The target probe records expected and actual OS, CPU, Python implementation,
version and ABI before rejecting any mismatch. Reviewed ARM targets explicitly
select these stable toolchains through process-level `DEVELOPER_DIR` for every
subsequent build step, without changing the global Xcode selection:

| Target | Developer directory | Required Xcode/build | Required SDK |
| --- | --- | --- | --- |
| `xcode-27`/Python 3.11 | `/Applications/Xcode_27.1.app/Contents/Developer` | 27.1 / 27A9275 | 27.0 |
| `macos-15` ARM/Python 3.13 | `/Applications/Xcode_16.4.app/Contents/Developer` | 16.4 / 16F6 | 15.5 |

Before validation, evidence retains every toolchain command's arguments, exit
status, stdout and stderr. Missing or failed commands and SDK/compiler paths
outside the selected developer directory reject the target. A different stable
version or release candidate is not implicitly accepted. The retained
`xcode-27` selection comes from the [reviewed immutable runner image manifest](https://github.com/actions/runner-images/blob/f4a4cde3482c9e05ed4015515fbce0767e404fa9/images/macos/xcode-27-arm64-Readme.md).
The macOS 15 selection uses the [reviewed immutable official runner image blob](https://api.github.com/repos/actions/runner-images/git/blobs/2aeb60782215315baafe27fa1fee83e036049300).
Other targets do not inherit either ARM toolchain selection. The exact
`xcode-27` label remains in actionlint's known-label configuration; unknown
runner labels remain rejected.

A new macOS 15 ARM/Python 3.13 result establishes only its actually recorded
OS/Python/ABI target, after that job passes. It does not establish current
macOS 15 ARM/Python 3.11 or 3.12 coverage. Historical macOS 15 results remain
historical evidence; macOS 26/27 and local results add coverage only for their
actual targets.

The mandatory image checks cover PNG, JPEG, TIFF, GIF and BMP and require native
JPEG, zlib and libtiff support. macOS CI reuses installed required libraries and
checks SDK zlib rather than upgrading unrelated optional libraries. JPEG2000,
WebP, fonts and color management remain target-dependent and are not certified
by these five-format checks; normal Pillow feature detection stays enabled.

## Audit and installed-binary evidence

The original installed-environment `pip-audit` report, stderr and exit code remain
unaltered. A local-version skip is not a clean audit. A second explicit query of
the upstream public version, Pillow 13.0.0, keeps its vulnerability coverage.
The separate decision may identify this exact advisory as
`patched-artifact-remediated` only after all required evidence passes.

Each controlled installation uses a fresh private pip cache. Its retained wheel
and `origin.json` must bind to the reviewed source archive. Before verification,
the wheel identity is frozen separately. Both actually imported C extensions,
`_imaging` and `_imagingmath`, must match that retained wheel and its RECORD,
with consistent installed, runtime and compiled versions. Rewriting the installed
RECORD cannot hide a changed extension. The exact fixed upstream regression suite,
ordinary image round trips and dependency checks must run against the installed
package outside its source tree.

Unknown skips, unrelated findings, new vulnerabilities in the public base,
missing or contradictory evidence, expired review, an altered artifact, and any
failed build or runtime test block the existing required audit gate. Raw scanner
outputs and the separate decision are retained even on failure. Source builds are
part of that required gate, rather than optional informational jobs. This proof
trusts the controlled build runner and toolchain; it does not establish resistance
to a malicious compiler or compromised runner.

## Upgrades and removal

Existing Home installations may reuse an older protocol-compatible Engine.
Installing a new Home candidate does not patch that Engine automatically. Upgrade
the Engine explicitly, then use Home's existing Check again action and verify its
reported build identity. Calendar-only Companion installation is independent.

The backport is temporary. Before the manifest's fixed review deadline, review
the upstream advisory and published versions. Once an official fixed Pillow
release is available, replace the downstream pin, repeat the same installation,
conversion and audit checks, and remove this special adjudication path. Do not
extend its scope to another vulnerability or silently renew its deadline.
Rollback tests establish reversibility; an older version with unpatched Pillow
must not be described as a security-safe rollback.
