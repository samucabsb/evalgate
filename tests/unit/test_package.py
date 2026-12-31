"""Smoke tests for package metadata and clean top-level imports."""

import evalgate


def test_package_exposes_semver_version() -> None:
    assert evalgate.__version__ == "1.0.0"
