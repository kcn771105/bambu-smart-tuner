"""项目与作者链接（GitHub 仓库、B 站、抖音）。

界面上的入口只有这一份数据源：左侧导航的「链接」菜单、使用说明页的「项目与作者」。
换账号只改这个文件里的常量，不需要动界面代码。

B 站使用空间 UID 直达主页；抖音只拿到抖音号，先指向站内搜索页，以后拿到 sec_uid
再替换 URL 常量即可。`configured()` 为 False 时界面渲染成「待公布」。
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote

from core.version import UPDATE_REPO


GITHUB_REPO = UPDATE_REPO
GITHUB_URL = f"https://github.com/{GITHUB_REPO}"

#: 作者 B 站昵称与空间 UID（用户提供），直达个人主页。
BILIBILI_NAME = "柯南小鸟"
BILIBILI_UID = "3546732222745220"
BILIBILI_URL = ("https://space.bilibili.com/" + BILIBILI_UID
                if "[" not in BILIBILI_UID
                else "https://search.bilibili.com/all?keyword=" + quote(BILIBILI_NAME))

#: 作者抖音号与昵称（用户提供）。sec_uid 未知，先用站内搜索页直达。
DOUYIN_NAME = "柯南小鸟"
DOUYIN_USER = "47061211543"
DOUYIN_URL = f"https://www.douyin.com/search/{DOUYIN_USER}"


@dataclass(frozen=True)
class CommunityLink:
    name: str      # 菜单/说明页里的名字
    detail: str    # 一句话说明
    url: str       # 目标地址；含占位符时表示还没公布
    icon: str = ""  # 左侧导航图标名（只有 GitHub 用）

    @property
    def ready(self) -> bool:
        return configured(self.url)

    @property
    def label(self) -> str:
        return self.name if self.ready else f"{self.name}（待公布）"


def configured(url: str) -> bool:
    """URL 里还有 [占位符] 就说明账号没填。"""
    return bool(url) and "[" not in url and "]" not in url


def links() -> tuple[CommunityLink, ...]:
    return (
        CommunityLink("GitHub 仓库", "源码、发行版与更新日志", GITHUB_URL, "link"),
        CommunityLink("B 站", f"UP 主：{BILIBILI_NAME} · 视频教程与实机演示", BILIBILI_URL),
        CommunityLink("抖音", f"抖音号：{DOUYIN_USER}（{DOUYIN_NAME}）· 短视频动态", DOUYIN_URL),
    )


def ready_links() -> tuple[CommunityLink, ...]:
    return tuple(link for link in links() if link.ready)
