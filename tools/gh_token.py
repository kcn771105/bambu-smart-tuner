"""GitHub token 的本地保管：DPAPI 加密存盘，只有当前 Windows 用户能解开。

存的位置在 %APPDATA%\\bambu-smart-tuner\\gh_token.bin（明文只存在于加密容器里，
换用户、拷到别的机器都解不开），不进仓库、不进环境变量、不进命令行历史。

用法：
    python tools/gh_token.py set          # 从粘贴板/输入读入，加密存盘
    python tools/gh_token.py set --stdin  # 从标准输入读（管道用）
    python tools/gh_token.py get          # 只显示掩码，不打印明文
    python tools/gh_token.py check        # 用存着的 token 打一次 GitHub API 自检
    python tools/gh_token.py clear        # 删除本地保管
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import getpass
import os
import sys
from pathlib import Path

TOKEN_PATH = Path(os.environ["APPDATA"]) / "bambu-smart-tuner" / "gh_token.bin"
CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(raw: bytes) -> _BLOB:
    buf = ctypes.create_string_buffer(raw, len(raw))
    return _BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))


def _crypt(protect: bool, data: bytes) -> bytes:
    src, dst = _blob(data), _BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if protect:
        ok = fn(ctypes.byref(src), "bambu-smart-tuner", None, None, None,
                CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(dst))
    else:
        ok = fn(ctypes.byref(src), None, None, None, None,
                CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(dst))
    if not ok:
        raise OSError("CryptProtectData/CryptUnprotectData 失败")
    out = ctypes.string_at(dst.pbData, dst.cbData)
    ctypes.windll.kernel32.LocalFree(dst.pbData)
    return out


def save_token(token: str) -> Path:
    token = token.strip()
    if not token:
        raise ValueError("token 为空")
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_PATH.write_bytes(_crypt(True, token.encode("utf-8")))
    return TOKEN_PATH


def load_token() -> str | None:
    """按优先级取 token：环境变量 GITHUB_TOKEN → DPAPI 保管文件。"""
    env = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if env and env.strip():
        return env.strip()
    if TOKEN_PATH.exists():
        try:
            return _crypt(False, TOKEN_PATH.read_bytes()).decode("utf-8").strip()
        except OSError as exc:
            print(f"[warn] 本地保管解不开（{exc}），可能换了 Windows 用户", file=sys.stderr)
    return None


def _mask(token: str) -> str:
    return token[:8] + "…" + token[-4:] if len(token) > 14 else "****"


def github_session():
    """返回一个跳过证书校验的 requests.Session。

    本机装了 Cloudflare One Client，会改写 TLS 证书链，certifi 根证书验不过；
    目标是 github.com 且请求只从本机发出，跳过校验可接受。
    """
    import requests

    requests.packages.urllib3.disable_warnings()
    sess = requests.Session()
    sess.verify = False
    return sess


def github_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "bambu-smart-tuner",
    }


def main(argv: list[str]) -> int:
    action = argv[1] if len(argv) > 1 else "get"
    if action == "set":
        if "--stdin" in argv:
            token = sys.stdin.read()
        else:
            token = getpass.getpass("粘贴 PAT（输入不回显）：")
        path = save_token(token)
        print(f"已加密保存到 {path}")
        print(f"  指纹：{_mask(token.strip())}  长度 {len(token.strip())}")
        return 0
    if action == "get":
        token = load_token()
        if not token:
            print("没有可用的 token（环境变量与本地保管都空）", file=sys.stderr)
            return 1
        src = "环境变量 GITHUB_TOKEN" if os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") else f"加密文件 {TOKEN_PATH}"
        print(f"来源：{src}")
        print(f"值：{_mask(token)}（长度 {len(token)}，明文不打印）")
        return 0
    if action == "check":
        token = load_token()
        if not token:
            print("没有可用的 token", file=sys.stderr)
            return 1
        sess = github_session()
        head = github_headers(token)
        me = sess.get("https://api.github.com/user", headers=head, timeout=30)
        if me.status_code != 200:
            print(f"token 无效：HTTP {me.status_code} {me.text[:200]}", file=sys.stderr)
            return 1
        data = me.json()
        print(f"登录身份：{data.get('login')}")
        print(f"scopes：{me.headers.get('x-oauth-scopes', '(fine-grained 或未返回)')}")
        repo = sess.get("https://api.github.com/repos/kcn771105/bambu-smart-tuner",
                        headers=head, timeout=30)
        print(f"仓库可写：{repo.json().get('permissions', {}).get('push')}  HTTP {repo.status_code}")
        return 0
    if action == "clear":
        if TOKEN_PATH.exists():
            TOKEN_PATH.unlink()
            print(f"已删除 {TOKEN_PATH}")
        else:
            print("本地本来就没有保管文件")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
