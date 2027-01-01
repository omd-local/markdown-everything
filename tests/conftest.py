"""Declare native filesystem capabilities required by positive integration tests."""
import os
import stat

import pytest


@pytest.fixture(scope="session")
def filesystem_capabilities(tmp_path_factory, record_testsuite_property):
    root = tmp_path_factory.mktemp("filesystem-capabilities")
    source = root / "probe"
    descriptor = os.open(source, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    try:
        try:
            os.fchmod(descriptor, 0o600)
            metadata = os.fstat(descriptor)
            mode_bits = stat.S_IMODE(metadata.st_mode) == 0o600
            private = (
                stat.S_ISREG(metadata.st_mode)
                and mode_bits
                and hasattr(os, "geteuid") and metadata.st_uid == os.geteuid()
                and stat.S_IMODE(root.stat().st_mode) == 0o700
                and root.stat().st_uid == os.geteuid()
            )
        except OSError:
            private = False
            mode_bits = False
    finally:
        os.close(descriptor)
    linked = root / "linked"
    try:
        os.link(source, linked, follow_symlinks=False)
        hardlinks = True
    except OSError:
        hardlinks = False
    capabilities = {"private_files": private, "mode_bits": mode_bits, "hardlinks": hardlinks}
    for name, value in capabilities.items():
        record_testsuite_property("filesystem_" + name, str(value).lower())
    linked.unlink(missing_ok=True)
    source.unlink()
    return capabilities


@pytest.fixture
def private_filesystem(filesystem_capabilities):
    if not filesystem_capabilities["private_files"]:
        pytest.skip("Unsupported filesystem capability: effective-owner regular files with exact 0600 permissions")


@pytest.fixture
def hardlink_filesystem(filesystem_capabilities):
    if not filesystem_capabilities["hardlinks"]:
        pytest.skip("Unsupported filesystem capability: atomic hardlink no-replace publication")


@pytest.fixture
def mode_permissions(filesystem_capabilities):
    if not filesystem_capabilities["mode_bits"]:
        pytest.skip("Unsupported filesystem capability: POSIX file permission bits")
