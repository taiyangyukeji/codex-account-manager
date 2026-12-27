# 项目规则

## 版本号

- 任何改动（功能、修复、界面、文档）都必须同步递增 `codex_account_manager.py` 中的 `APP_VERSION`，不允许同一版本号下积累多次改动。
- 递增方式：`python bump_version.py`（修订号）/ `python bump_version.py minor`（新功能）/ `python bump_version.py major`（不兼容改动）。
- 递增后必须在 `README.md` 的「版本与更新日志」顶部补一条当前版本的变更记录。
- 打 Git tag 时与 `APP_VERSION` 保持一致，例如 `v1.1.0`；打包 EXE 会自动读取该版本号写入文件属性。
