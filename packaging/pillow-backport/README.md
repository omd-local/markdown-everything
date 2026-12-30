# Temporary Pillow security backport

This is OMD's downstream Pillow **13.0.0+omd.1**, not an official Pillow
release. It applies the unmodified upstream
[PR #10641](https://github.com/python-pillow/Pillow/pull/10641) fix for
[CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
to the hash-pinned official 13.0.0 source archive.

`manifest.json` is the reviewed input/output contract. The builder uses Python's
standard library and the existing `git apply` tool. From the Engine repository:

```sh
python packaging/pillow-backport/build_backport.py --output-dir /new/private/build-directory
```

The output directory must not already exist. The command downloads and verifies
the official source and patch before extraction, rejects links and escaping
archive members, applies the exact patch, and verifies the complete tree diff.
Only the two upstream patch files and three version metadata files change.
Pillow's original license and every other source file remain unchanged. The
resulting source tarball has sorted entries and fixed timestamps/ownership;
its digest must match the independently reviewed manifest. `provenance.json`
records the inputs, patch, changed files, archive identity and preserved license.
`official.patch` retains a byte-for-byte copy for review; production rebuilds
fetch and hash-check the official commit URL again.

Pillow 13 conversion dependencies require Python **3.11 or later**, a C toolchain,
and Pillow's [native build prerequisites](https://pillow.readthedocs.io/en/stable/installation/building-from-source.html).
The dependency-free OMD core retains Python 3.10 support. The source archive is
ABI-independent; successful compilation and codec support must still be proven
on each accepted target, rather than inferred from this property.

The maintained archive is distributed through the dedicated GitHub prerelease
`pillow-13.0.0-omd.1`. OMD's conversion dependency references its exact URL and
SHA256. [Local versions cannot be uploaded to PyPI](https://packaging.python.org/en/latest/specifications/version-specifiers/#local-version-identifiers);
OMD metadata with a direct URL is for the existing GitHub/tap release channel,
not an upload to a public package index.

The local version alone is **not** a clean security audit. Keep the raw installed
audit, query the public Pillow 13.0.0 baseline, and require the separate strict
source-to-wheel-to-installed-binary proof and official installed regression.
Every unrelated vulnerability or incomplete coverage still blocks release.
The temporary evidence-based policy expires **2027-01-13 00:00 UTC**; migrate to
an official fixed release after equivalent install/runtime validation and remove
this backport path. Never replace previously published assets or claim that
existing installations have automatically upgraded.
