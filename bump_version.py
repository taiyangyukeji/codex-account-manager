#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""版本号递增脚本：修改 codex_account_manager.py 中的 APP_VERSION。

用法：
    python bump_version.py            # 默认递增修订号 1.1.0 -> 1.1.1
    python bump_version.py patch|minor|major
    python bump_version.py --set 1.2.0
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENTRY = ROOT / "codex_account_manager.py"
PATTERN = re.compile(r'(^APP_VERSION\s*=\s*")(\d+\.\d+\.\d+)(")', re.MULTILINE)


def current_version(text: str) -> str:
    match = PATTERN.search(text)
    if not match:
        raise SystemExit(f"未能在 {ENTRY.name} 中找到 APP_VERSION")
    return match.group(2)


def next_version(version: str, part: str) -> str:
    major, minor, patch = (int(x) for x in version.split("."))
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def main(argv: list[str]) -> int:
    text = ENTRY.read_text(encoding="utf-8")
    old = current_version(text)

    if len(argv) >= 2 and argv[0] == "--set":
        new = argv[1]
        if not re.fullmatch(r"\d+\.\d+\.\d+", new):
            print("版本号格式应为 X.Y.Z")
            return 1
    else:
        part = argv[0] if argv else "patch"
        if part not in ("patch", "minor", "major"):
            print("用法：python bump_version.py [patch|minor|major] 或 --set X.Y.Z")
            return 1
        new = next_version(old, part)

    ENTRY.write_text(PATTERN.sub(rf"\g<1>{new}\g<3>", text, count=1), encoding="utf-8")
    print(f"版本号：{old} -> {new}（已写入 {ENTRY.name}）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
