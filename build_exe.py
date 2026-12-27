#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打包脚本：把 codex_account_manager.py 打成单文件 EXE（dist\\CodexAccountManager.exe）。

用法：
    pip install pyinstaller
    python build_exe.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENTRY = ROOT / "codex_account_manager.py"
ICON = ROOT / "app.ico"
NAME = "CodexAccountManager"
DIST = ROOT / "dist"


def main() -> int:
    if not ENTRY.exists():
        print(f"缺少入口文件：{ENTRY}")
        return 1
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("未安装 PyInstaller，请先执行：\n    pip install pyinstaller")
        return 1

    work = Path(tempfile.gettempdir()) / f"{NAME}-build"
    spec = Path(tempfile.gettempdir()) / f"{NAME}-spec"
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(spec, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    spec.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        NAME,
        "--distpath",
        str(DIST),
        "--workpath",
        str(work),
        "--specpath",
        str(spec),
    ]
    if ICON.exists():
        cmd += ["--icon", str(ICON), "--add-data", f"{ICON}{os.pathsep}."]
    cmd.append(str(ENTRY))

    print("执行：", " ".join(cmd))
    result = subprocess.run(cmd, cwd=str(ROOT))
    if result.returncode != 0:
        print("打包失败")
        return result.returncode

    exe = DIST / f"{NAME}.exe"
    if exe.exists():
        print(f"\n打包完成：{exe}  ({exe.stat().st_size / 1024 / 1024:.1f} MB)")
        return 0
    print("打包结束但未找到 EXE")
    return 1


if __name__ == "__main__":
    sys.exit(main())
