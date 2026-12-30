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
macOS 15 ARM/Python 3.11–3.13, and macOS 15 Intel/Python 3.12. The current
matrix does not establish macOS 26 or 27 ARM source-build coverage. Earlier
macOS 15 allocations and retries, and a later `xcode-27`/Python 3.13
allocation and its retry, failed before any step executed. Those capacity
failures remain failed historical records.

On [the subsequent 4a6c run's second attempt](https://github.com/omd-local/markdown-everything/actions/runs/52778334990/attempts/2),
macOS 15 ARM/Python 3.13 actually passed. The `xcode-27`/Python 3.11 and
macOS 26 ARM/Python 3.12 jobs both ended cancelled with official notices that
a hosted runner was not acquired, no runner allocation and no executed steps.
Only the macOS 26 job also carried an ARM capacity notice. Those two failed
allocations are replaced by macOS 15 ARM/Python 3.11 and 3.12; the successful
Python 3.13 target remains. Every new head must pass all seven source targets
and both production profiles through the same source, installed-binary,
regression, codec and audit checks. Earlier results do not substitute for
current-head evidence.

The [0fd run](https://github.com/omd-local/markdown-everything/actions/runs/52788785583)
subsequently failed all three macOS 15 ARM allocations before any runner or
step was assigned. Each had the official hosted-runner-not-acquired failure
and an ARM capacity notice. Its six dependency proofs and separate canonical
source artifact do not establish the missing three ARM results.

CI now schedules the three ARM ABI cases sequentially on one hosted macOS 15
runner, with a separate explicit setup-python executable, private venv without
system packages, cache, source/repeat builds and evidence directory per case.
This is one shared host, not three independent host samples. Ubuntu and Intel
keep their existing single-case environments; both production profiles keep
their full audits. Fourteen jobs still cover seven source cases and two
production profiles, yielding nine independently checked dependency proofs.
The canonical source archive and PR wheel are additional artifacts.

Each ARM case retains a 25-minute total deadline across its visible stages;
the bundle has 100 minutes for all three cases plus setup and uploads. A timed
out command terminates its process group and records a failed outcome. A case
failure does not suppress later independent cases, but the bundle, stable
dependency aggregate and wheel gate reject any failed, skipped, cancelled or
missing case/stage/upload. Runner loss or whole-job cancellation can prevent
later execution and therefore fails the complete proof requirement.

Each successful ARM artifact includes `case-boundary.json`, cross-checked
against actual interpreter prefixes/configuration, imported module paths,
wheel-cache/source paths, raw runtime commands and their working directories.
It records the run/attempt, PR event head separately from the checkout commit
and tree, private real directories, ordered stages and raw command hashes.
Cross-case path reuse or incomplete evidence is rejected. This scheduling
change needs fresh exact-head and subsequent main results; prior passing
results and the published b7 tag do not validate a new checkout.

Source-proof uploads include hidden files within each existing generated
evidence directory, including pytest cache metadata named by the complete
inventory. Upload scope does not extend to the checkout or home directory;
the independent inventory and hash checks still reject missing evidence.

The target probe records expected and actual OS, CPU, Python implementation,
version and ABI before rejecting any mismatch. All three macOS 15 ARM targets
explicitly select this stable toolchain through process-level `DEVELOPER_DIR`
for every subsequent build step, without changing the global Xcode selection:

| Target | Developer directory | Required Xcode/build | Required SDK |
| --- | --- | --- | --- |
| `macos-15` ARM/Python 3.11–3.13 | `/Applications/Xcode_16.4.app/Contents/Developer` | 16.4 / 16F6 | 15.5 |

Before validation, evidence retains every toolchain command's arguments, exit
status, stdout and stderr. Missing or failed commands and SDK/compiler paths
outside the selected developer directory reject the target. A different stable
version or release candidate is not implicitly accepted. The macOS 15 selection
uses the [reviewed immutable official runner image blob](https://api.github.com/repos/actions/runner-images/git/blobs/2aeb60782215315baafe27fa1fee83e036049300).
Ubuntu and macOS 15 Intel targets do not inherit the ARM toolchain selection.

Passing new-head jobs establish only their actually recorded OS, Python and ABI
combinations. Older macOS 15/26/27 and local results remain historical evidence
for their actual targets and heads; they do not establish the current matrix's
coverage or add current macOS 26/27 ARM coverage.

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
