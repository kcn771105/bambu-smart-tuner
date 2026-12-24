"""Application identity and stable release version comparison."""

import importlib.util
import os
import re
import sys

APP_NAME = "Bambu Smart Tuner"
APP_VERSION = "1.4.2"
UPDATE_REPO = "kcn771105/bambu-smart-tuner"
UPDATE_BRANCH = "main"
EDITION_SUFFIX = "付费版"


def is_paid_build() -> bool:
    """Whether this process is the private paid build (same version core + suffix).

    Source runs follow BST_EDITION (the build scripts set it to paid/free); a
    frozen build is paid exactly when it carries the private premium package.
    """
    if getattr(sys, "frozen", False):
        try:
            return importlib.util.find_spec("premium") is not None
        except (ImportError, ValueError):
            return False
    return os.environ.get("BST_EDITION", "").strip().lower() == "paid"


def edition_suffix() -> str:
    return EDITION_SUFFIX if is_paid_build() else ""


def display_name() -> str:
    suffix = edition_suffix()
    return f"{APP_NAME} {suffix}" if suffix else APP_NAME


def version_label() -> str:
    """Free: 1.6.0. Paid: 1.6.0-付费版 (same numeric version, marked suffix)."""
    suffix = edition_suffix()
    return f"{APP_VERSION}-{suffix}" if suffix else APP_VERSION


def app_version_text() -> str:
    return f"{APP_NAME} {version_label()}"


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
