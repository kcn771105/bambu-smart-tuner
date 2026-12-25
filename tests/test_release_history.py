"""Offline checks for the earlier-release notes shown in the update dialog."""
from __future__ import annotations

import json
from unittest import mock

import pytest

from core import updater


class _Response:
    def __init__(self, payload, status=200, headers=None):
        self.status = status
        self.headers = headers or {}
        self._body = json.dumps(payload).encode("utf-8")

    def read(self, *args):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _item(tag, *, branch="main", draft=False, prerelease=False, body="# 说明"):
    return {
        "tag_name": tag,
        "name": tag,
        "target_commitish": branch,
        "draft": draft,
        "prerelease": prerelease,
        "published_at": "2026-12-25T00:00:00Z",
        "body": body,
        "html_url": f"https://github.com/{updater.UPDATE_REPO}/releases/tag/{tag}",
        "assets": [],
    }


def test_history_keeps_mainline_stable_releases_newest_first(monkeypatch):
    payload = [
        _item("v1.5.0"), _item("v1.7.0"), _item("v1.6.0"),
        _item("v1.9.0", draft=True), _item("v1.8.0", prerelease=True),
        _item("v1.4.0", branch="dev"), {"tag_name": "nightly"},
    ]
    monkeypatch.setattr(updater, "_get", lambda url, timeout, **headers: _Response(payload))
    notes = updater.fetch_release_history(limit=8)
    assert [note.tag_name for note in notes] == ["v1.7.0", "v1.6.0", "v1.5.0"]
    assert notes[0].version_tuple == (1, 7, 0)
    assert notes[0].body == "# 说明"
    assert notes[0].html_url.endswith("/v1.7.0")


def test_history_skips_the_release_already_on_screen_and_honours_limit(monkeypatch):
    payload = [_item(tag) for tag in ("v1.7.0", "v1.6.0", "v1.5.0", "v1.4.0")]
    monkeypatch.setattr(updater, "_get", lambda url, timeout, **headers: _Response(payload))
    notes = updater.fetch_release_history(limit=2, exclude_tag="v1.7.0")
    assert [note.tag_name for note in notes] == ["v1.6.0", "v1.5.0"]


def test_history_reports_github_errors(monkeypatch):
    monkeypatch.setattr(updater, "_get", lambda url, timeout, **headers: _Response([], status=403))
    with pytest.raises(updater.UpdateError, match="频率"):
        updater.fetch_release_history()


def test_history_rejects_invalid_payload(monkeypatch):
    monkeypatch.setattr(updater, "_get", lambda url, timeout, **headers: _Response({"message": "x"}))
    with pytest.raises(updater.UpdateError, match="无效"):
        updater.fetch_release_history()


def test_history_tolerates_missing_body(monkeypatch):
    item = _item("v1.6.0")
    item["body"] = None
    monkeypatch.setattr(updater, "_get", lambda url, timeout, **headers: _Response([item]))
    notes = updater.fetch_release_history()
    assert notes and notes[0].body == ""


def test_history_does_not_follow_a_foreign_next_page(monkeypatch):
    item = _item("v1.6.0")
    link = {"Link": '<https://evil.example/releases?page=2>; rel="next"'}
    monkeypatch.setattr(updater, "_get", lambda url, timeout, **headers: _Response([item], headers=link))
    with pytest.raises(updater.UpdateError, match="分页"):
        updater.fetch_release_history()