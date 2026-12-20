# AI 收件箱（AI Inbox）

把各种 Agent 收集到的信息集中推送到**你自己的服务器**，再用**微信小程序**随时查看的私人信息管家。
后端 FastAPI + SQLite 单文件，数据完全自托管，不依赖任何第三方服务。

```text
各种 Agent / 脚本 ──HTTP POST──▶ 你的服务器 (FastAPI + SQLite) ◀──HTTPS── 微信小程序
     (生产者)                        (中转 + 存储 + API)              (消费端)
```

## 快速开始

1. **部署后端** —— 照着 [AI_DEPLOY_GUIDE.md](AI_DEPLOY_GUIDE.md) 做（这份文档**可以直接交给 AI 助手执行**）
2. **导入小程序** —— 用微信开发者工具打开 `miniprogram/`，填入你自己的 AppID
3. **让 Agent 推送** —— 带 `X-API-Key` 调 `POST /api/inbox`，详见 [docs/API.md](docs/API.md)

## 功能

- **四分类互斥文件夹**：未读 / 归档 / 收藏 / 知识库，一条消息只属于一个分类
- **Agent 推送**：一行 HTTP 请求投递标题、Markdown 正文、链接、标签、结构化元数据；推送时可直接指定落点（`is_read` / `is_starred` / `is_knowledge`），支持批量
- **搜索与筛选**：关键词、按来源、按标签、按状态组合筛选、分页
- **Markdown 渲染**：详情页渲染标题 / 列表 / 加粗 / 代码块，摘要自动剥离标记
- **长按多选**：批量删除 / 批量收藏 / 批量入知识库
- **单条分享**：随机短码 + 只读落地页，转发给微信好友，可随时撤销（默认 7 天）
- **归档自动清理**：开关打开后每天北京时间 03:00 物理删除归档满 N 天的消息；未读、收藏、知识库永不删除
- **Obsidian 知识库同步**：消息移入知识库后用 Webhook 通知同步服务写入 Obsidian，同步状态与文件路径回写数据库
- **双运行模式**：默认演示模式（本机示例数据，无需服务器），在设置页验证密码后切到远程模式

## 目录结构

```text
ai-inbox/
├── AI_DEPLOY_GUIDE.md        # 部署指南（人可读，AI 可直接执行）
├── AGENTS.md                 # 协作与文档同步规则
├── server/                   # 后端服务（部署到你的服务器）
│   ├── app/                  # FastAPI 应用（main / auth / config / database / kb_webhook / cleanup / logs / schemas）
│   ├── tests/                # 离线单元测试（pytest）
│   ├── .env.example          # 配置模板
│   ├── Dockerfile            # python:3.11-slim，已设 TZ=Asia/Shanghai
│   ├── docker-compose.yml    # 一键启动，端口 8000，数据挂载 ./data
│   └── requirements.txt      # 直接依赖全部 == 锁定
├── miniprogram/              # 微信小程序工程
│   ├── pages/                # 列表 / 详情 / 搜索 / 标签 / 登录 / 设置 / 分享
│   ├── components/wemark/    # Markdown 渲染组件（源码内置，无需 npm 构建）
│   └── utils/                # api.js（远程） + store.js（演示数据）
├── scripts/
│   └── check_deploy_doc.js   # 部署文档与代码版本一致性校验
└── docs/
    ├── DEPLOYMENT.md         # 部署细节（Docker / systemd / nginx）
    └── API.md                # 完整接口契约 + 推送示例
```

## 文档

| 文档 | 用途 |
|---|---|
| [AI_DEPLOY_GUIDE.md](AI_DEPLOY_GUIDE.md) | 部署总指南：给人和 AI 的分阶段执行说明 + 验收清单 |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | 部署细节与常见问题 |
| [docs/API.md](docs/API.md) | 接口契约、字段说明、curl / Python 推送示例 |

## 安全提示

- **不要**把 `server/.env`、任何 API Key、访问密码或小程序上传私钥提交到仓库（本仓库已用 `.gitignore` 排除）。
- 小程序只接受 **HTTPS**，证书必须是公网可信证书，自签证书一定失败。
- 「归档自动清理」会**物理删除**消息且不可恢复，升级 / 重建容器前请先备份 `server/data/inbox.db`。

## 版本

| 组件 | 版本 |
|---|---|
| 后端 | `1.2.0` |
| 小程序 | `1.2.1` |
| 部署文档 | `1.2.1` |

本仓库暂未附加开源许可证。

## 改动记录

### 2026-12-20 · 新消息横幅不再被未读数去重吞掉

- 改了什么：`server/app/bark_notify.py` 的 `_dispatch()` 仅对静默角标同步（`level=passive` 且 `isArchive=0`）按 `_last_badge` 去重；`notify_new_message` / `notify_batch` 的新消息横幅（`level=active`、`isArchive=1`）只要未被静音就始终推送，badge 仍为当前未读数。`_last_badge` 仍只在 HTTP 200 后更新。
- 为什么：iOS 剪藏（`source=ios-clip`）默认 `is_read=True`，入库后未读数仍为 0；此前已推过 `badge=0`，`_last_badge` 去重导致所有新消息横幅被直接跳过，Bark 无 `/push`。
- 怎么验证的：补充 `server/tests/test_bark_notify.py` 用例覆盖 badge 未变时 alert 仍推送、批量 alert、alert 后 `_last_badge` 更新、失败不污染、静默同值仍跳过、静音仍跳过；本地离线 pytest 全部通过（123 passed）。
