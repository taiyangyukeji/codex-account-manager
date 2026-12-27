#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打包脚本：把 codex_account_manager.py 打成单文件 EXE（dist\\CodexAccountManager.exe）。

用法：
    pip install pyinstaller
    python build_exe.py
"""

from __future__ import annotations

import os
import re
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

VERSION_PATTERN = re.compile(r'^APP_VERSION\s*=\s*"([^"]+)"', re.MULTILINE)


def read_version() -> str:
    """从源码里读取 APP_VERSION，保证 EXE 版本与界面显示一致。"""
    match = VERSION_PATTERN.search(ENTRY.read_text(encoding="utf-8"))
    if not match:
        raise SystemExit(f"未能在 {ENTRY.name} 中找到 APP_VERSION")
    return match.group(1)


def write_version_file(path: Path, version: str) -> None:
    """生成 PyInstaller 版本资源文件，让 EXE 属性里显示版本号。"""
    nums = [int(part) for part in re.findall(r"\d+", version)[:4]]
    nums += [0] * (4 - len(nums))
    quad = ", ".join(str(n) for n in nums)
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({quad}),
    prodvers=({quad}),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404b0',
        [StringStruct('CompanyName', 'Codex Account Manager'),
         StringStruct('FileDescription', 'Codex Account Manager'),
         StringStruct('FileVersion', '{version}'),
         StringStruct('InternalName', '{NAME}'),
         StringStruct('OriginalFilename', '{NAME}.exe'),
         StringStruct('ProductName', 'Codex Account Manager'),
         StringStruct('ProductVersion', '{version}')])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""
    path.write_text(text, encoding="utf-8")


def main() -> int:
    if not ENTRY.exists():
        print(f"缺少入口文件：{ENTRY}")
        return 1
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("未安装 PyInstaller，请先执行：\n    pip install pyinstaller")
        return 1

    version = read_version()
    print(f"打包版本：v{version}")

    work = Path(tempfile.gettempdir()) / f"{NAME}-build"
    spec = Path(tempfile.gettempdir()) / f"{NAME}-spec"
    version_file = Path(tempfile.gettempdir()) / f"{NAME}-version.txt"
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(spec, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    spec.mkdir(parents=True, exist_ok=True)
    write_version_file(version_file, version)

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
        "--version-file",
        str(version_file),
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
        print(f"\n打包完成 v{version}：{exe}  ({exe.stat().st_size / 1024 / 1024:.1f} MB)")
        return 0
    print("打包结束但未找到 EXE")
    return 1


if __name__ == "__main__":
    sys.exit(main())
