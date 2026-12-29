# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""The libraries of the page are the recorded ones."""

import hashlib
import re

from .conftest import ROOT

VENDOR = ROOT / "src" / "cidashboard" / "page" / "vendor"


def test_checksums():
    rows = re.findall(
        r"^\| `([^`]+\.js)` \|.*\| `([0-9a-f]{64})` \|$", (VENDOR / "README.md").read_text(), re.M
    )
    assert sorted(name for name, _ in rows) == sorted(path.name for path in VENDOR.glob("*.js"))
    for name, checksum in rows:
        assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == checksum, name
