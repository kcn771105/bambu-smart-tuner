"""Application identity and stable release version comparison."""

import re

APP_NAME = "Bambu Smart Tuner"
APP_VERSION = "1.3.4"
UPDATE_REPO = "kcn771105/bambu-smart-tuner"
UPDATE_BRANCH = "main"

_STABLE_VERSION = re.compile(r"v?([0-9]+)\.([0-9]+)(?:\.([0-9]+))?")


def parse_stable_version(tag: str) -> tuple[int, int, int] | None:
    if not isinstance(tag, str):
        return None
    match = _STABLE_VERSION.fullmatch(tag)
    if match is None:
        return None
    major, minor, patch = match.groups(default="0")
    try:
        return int(major), int(minor), int(patch)
    except ValueError:
        return None


def is_newer_version(latest_tag: str, current_version: str = APP_VERSION) -> bool:
    latest = parse_stable_version(latest_tag)
    current = parse_stable_version(current_version)
    return latest is not None and current is not None and latest > current
