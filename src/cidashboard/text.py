# SPDX-FileCopyrightText: 2026 TiaC Systems
# SPDX-License-Identifier: Apache-2.0
"""Make text from other sources safe to print."""

import unicodedata


def clean(value: object, limit: int = 200) -> str:
    """Return one line without control characters, at most `limit` characters.

    Names from a project or from GitHub are untrusted. A line break in a name
    can start a command in the log of a workflow.
    """
    text = "".join(" " if unicodedata.category(c).startswith(("C", "Z")) else c for c in str(value))
    text = text.replace("##[", "## [")
    return text if len(text) <= limit else text[: limit - 3] + "..."
