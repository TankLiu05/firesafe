"""Object key and filename helpers for stored building assets.

Every building keeps its assets under a generated prefix:

    buildings/<prefix>/source.dxf
    buildings/<prefix>/model.js

The prefix is independent of the database id so files can be uploaded before
the row is committed.
"""

from __future__ import annotations

import re
import uuid
from pathlib import PurePath


MAX_DXF_BYTES = 25 * 1024 * 1024
MAX_MODEL_BYTES = 50 * 1024 * 1024

_UNSAFE_FILENAME = re.compile(r'[\\/:*?"<>|\r\n\t\x00]+')


def sanitize_filename(name: str | None, fallback: str) -> str:
    """Strip path separators and control characters from an uploaded filename."""
    cleaned = _UNSAFE_FILENAME.sub("_", (name or "").strip()).strip(". ")
    return (cleaned or fallback)[:200]


def suffix_of(name: str | None) -> str:
    return PurePath(name or "").suffix.lower()


def new_asset_prefix() -> str:
    return uuid.uuid4().hex


def dxf_object_key(prefix: str) -> str:
    return f"buildings/{prefix}/source.dxf"


def model_object_key(prefix: str) -> str:
    return f"buildings/{prefix}/model.js"
