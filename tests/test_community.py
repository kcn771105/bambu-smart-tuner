"""项目与作者链接（core/community.py）的回归测试。"""

from __future__ import annotations

from urllib.parse import quote

from core import community
from core.version import UPDATE_REPO


def test_links_expose_github_bilibili_and_douyin():
    items = community.links()
    names = [item.name for item in items]
    assert names == ["GitHub 仓库", "B 站", "抖音"]
    assert all(item.ready for item in items)
    assert all(item.detail for item in items)


def test_github_link_points_at_update_repo():
    link = community.links()[0]
    assert link.url == f"https://github.com/{UPDATE_REPO}"
    assert link.icon == "link"


def test_bilibili_link_points_at_author_space():
    link = community.links()[1]
    assert link.url == "https://space.bilibili.com/3546732222745220"
    assert community.BILIBILI_UID == "3546732222745220"
    assert "柯南小鸟" in link.detail


def test_douyin_link_uses_author_account():
    link = community.links()[2]
    assert link.url == "https://www.douyin.com/search/47061211543"
    assert "47061211543" in link.detail
    assert "柯南小鸟" in link.detail


def test_placeholder_urls_are_not_ready():
    assert community.configured("https://github.com/owner/repo") is True
    assert community.configured("https://space.bilibili.com/[BILI_UID]") is False
    assert community.configured("") is False
    assert len(community.ready_links()) == len(community.links())
