# Codex 多账号管理器

一个纯本地运行的 Windows 桌面小工具，用来在多个 ChatGPT（Codex）账号之间快速切换。

它会把你每个账号的登录凭据分别存档，需要时一键写入 `~/.codex/auth.json`，让 Codex 立刻改用另一个账号，并可自动重启 Codex 使切换生效。

> 界面用 tkinter 手写，无第三方运行时依赖，单文件即可运行。

## 界面预览

主界面：账号列表、套餐标识、额度与重置时间、当前使用状态

![主界面](docs/screenshots/main.png)

| 添加账号 | 设置 |
| --- | --- |
| ![添加账号](docs/screenshots/add-account.png) | ![设置](docs/screenshots/settings.png) |

账号管理：邮箱、账号 ID、令牌有效期、存档与使用时间、额度与重置时间

![账号管理](docs/screenshots/account-manage.png)

## 功能特性

- **多账号存档**：读取 Codex 当前的 `auth.json`，一键存成独立档案
- **一键切换**：切换前自动备份现有凭据、把即将被覆盖的账号令牌回存，再写入目标账号
- **自动重启**：切换后自动结束并重新启动 Codex（可在设置中关闭）
- **登录新账号**：用隔离的 `CODEX_HOME` 起一条独立登录会话，浏览器授权完成后自动抓取凭据入档，不污染当前登录态
- **令牌在线续期**：基于 `refresh_token` 调用 OpenAI OAuth 接口换取新的 `access_token` / `id_token`，支持走代理
- **状态一眼可见**：账号列表展示邮箱、套餐类型（Plus / Pro / Team / Business / Enterprise / Free）、最后使用时间、令牌是否过期
- **额度与重置时间**：显示每个账号的 5 小时 / 每周剩余额度、重置时间（按额度计费的工作区显示月度额度）以及可用重置次数，启动时与点「刷新状态」时自动更新
- **账号管理**：重命名、导出单个账号 JSON、删除
- **代理支持**：可手动填写，也可自动探测本机常见代理端口（7897 / 7890 / 10809 / …）
- 界面底部有「GitHub 源码」链接，点击用浏览器打开项目仓库
- 深色界面，`F5` 刷新状态

## 环境要求

- Windows 10 / 11（依赖 `ChatGPT.exe`、AUMID 唤起等 Windows 特性，不跨平台）
- 运行源码：Python 3.8+ 与自带的 tkinter
- 已安装并登录过 Codex 桌面端（需要存在 `~/.codex/auth.json`）
- 打包 EXE：`pip install pyinstaller`

## 使用方式

### 直接运行源码

```bash
python codex_account_manager.py
```

### 运行打包好的 EXE

```bash
python build_exe.py
```

产物位于 `dist/CodexAccountManager.exe`（单文件，双击即可运行）。

### 典型流程

1. 先在 Codex 里正常登录一个账号，打开本工具，点「+ 添加账号」→「保存当前账号」，把它收进档案
2. 需要添加其他账号时，点「登录新账号」，在浏览器里完成授权，成功后自动入档
3. 之后在列表里点某个账号的「切换」，凭据即被写入 `~/.codex/auth.json`，Codex 自动重启并生效
4. 令牌过期时，在账号卡片上点「续期令牌」

## 数据存放位置

| 路径 | 用途 |
| --- | --- |
| `~/.codex/auth.json` | Codex 当前生效的登录凭据（被本工具读写） |
| `~/.codex-manager/accounts/` | 各账号的凭据档案 |
| `~/.codex-manager/backups/` | 每次写入前的自动备份 |
| `~/.codex-manager/settings.json` | 设置项（自动重启、Codex 路径、代理） |
| `~/.codex-manager/login-session/` | 「登录新账号」用的隔离会话目录 |

可用环境变量 `CODEX_HOME`、`CODEX_MANAGER_HOME` 覆盖上述根目录。

## 安全提醒

- 账号档案里存的是**明文** OAuth 令牌与 refresh token，等同于账号登录态。请勿把 `~/.codex-manager` 目录提交到 Git、上传网盘或分享给他人
- 本工具不与任何第三方服务器通信，唯一的网络请求是发往 `auth.openai.com` 的令牌续期与发往 `chatgpt.com/backend-api/wham/usage` 的额度查询
- 本工具仅在本机读写文件，不修改、也不代理 Codex 自身的流量

## 版本与更新日志

版本号定义在 `codex_account_manager.py` 的 `APP_VERSION`，标题栏、界面头部、设置页与打包出的 EXE 文件属性中都显示同一个版本号。

**每次改动都要递增版本号**，采用语义化版本 `主版本.次版本.修订号`：

| 改动类型 | 递增规则 | 示例 |
| --- | --- | --- |
| 修复、文案、界面微调 | 修订号 +1 | `1.1.0` → `1.1.1` |
| 新增功能 | 次版本号 +1，修订号清零 | `1.0.x` → `1.1.0` |
| 不兼容的大改版 | 主版本号 +1 | `1.x` → `2.0.0` |

递增版本号（会直接改写源码里的 `APP_VERSION`）：

```bash
python bump_version.py          # 修订号 +1
python bump_version.py minor    # 次版本号 +1
python bump_version.py --set 2.0.0
```

更新日志（新版本写最上面）：

- **v1.2.0**：界面底部新增「GitHub 源码」链接，点击用浏览器打开项目仓库
- **v1.1.1**：新增「账号管理」界面截图，截图中的邮箱与账号 ID 均为测试数据
- **v1.1.0**：界面显示版本号（标题栏、头部、设置页），打包 EXE 写入版本信息，新增 `bump_version.py`
- **v1.0.0**：首个公开版本

## 项目结构

```
codex_account_manager.py   # 全部逻辑与界面（单文件，APP_VERSION 在此）
build_exe.py               # PyInstaller 打包脚本（自动写入 EXE 版本信息）
bump_version.py            # 递增 APP_VERSION 的小工具
app.ico                    # 应用图标
```

## 免责声明

本项目仅供个人学习与本地账号管理使用，与 OpenAI 无任何关联。使用本工具可能涉及对第三方服务条款的解读，请自行评估风险；因使用本工具造成的账号异常、数据丢失或其他后果，由使用者自行承担。

## License

[MIT](LICENSE)
