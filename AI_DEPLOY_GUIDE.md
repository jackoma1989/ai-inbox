<!-- ai-inbox-deploy-doc
doc_version: 1.2.1
server_version: 1.2.0
miniprogram_version: 1.2.1
updated: 2026-12-09
-->

# AI 收件箱 · 自托管部署指南（AI 可直接执行版）

> **适用版本**：后端 `1.2.0` ｜ 小程序 `1.2.1` ｜ 文档版本 `1.2.1` ｜ 更新日期 `2026-12-09`
> **源码仓库**：<https://github.com/jackoma1989/ai-inbox>
> **本文档链接（发给 AI 用这个）**：<https://github.com/jackoma1989/ai-inbox/blob/main/AI_DEPLOY_GUIDE.md>
> 备用 raw 链接（部分网络下 `raw.githubusercontent.com` 不可达）：<https://raw.githubusercontent.com/jackoma1989/ai-inbox/main/AI_DEPLOY_GUIDE.md>

这是一份**既能给人读、也能直接交给 AI 执行**的部署说明。把整份文档（或上面的链接）发给 Claude / Codex / Gemini 等 AI 助手，再附上你的服务器信息，它就能按步骤把服务部署起来并完成自检。

**给 AI 的一句话任务示例**：

```text
请阅读 https://github.com/jackoma1989/ai-inbox/blob/main/AI_DEPLOY_GUIDE.md ，
按照里面的步骤把「AI 收件箱」部署到我的服务器，并完成全部验收。
我的信息：服务器 SSH = xxx，域名 = xxx，微信小程序 AppID = xxx。
```

---

## 目录

- [0. 给 AI 的执行须知（务必先读）](#0-给-ai-的执行须知务必先读)
- [1. 这套系统是什么](#1-这套系统是什么)
- [2. 获取源码](#2-获取源码)
- [3. 阶段一：部署后端（Docker，推荐）](#3-阶段一部署后端docker推荐)
- [4. 阶段二：配置 HTTPS 与反向代理](#4-阶段二配置-https-与反向代理)
- [5. 阶段三：配置微信小程序](#5-阶段三配置微信小程序)
- [6. 阶段四：让 Agent 往里推送](#6-阶段四让-agent-往里推送)
- [7. 阶段五：可选能力（自动清理 / 知识库同步 / 分享）](#7-阶段五可选能力自动清理--知识库同步--分享)
- [8. 阶段六：全链路验收清单](#8-阶段六全链路验收清单)
- [9. 升级与数据迁移](#9-升级与数据迁移)
- [10. 常见问题](#10-常见问题)
- [11. 接口速查](#11-接口速查)
- [12. 文档维护约定](#12-文档维护约定)

---

## 0. 给 AI 的执行须知（务必先读）

### 0.1 你的任务

把「AI 收件箱」部署到用户自己的服务器上，并让用户的微信小程序连上它。系统由两部分组成：

```text
各种 Agent / 脚本 ──HTTP POST──▶ 你的服务器 (FastAPI + SQLite) ◀──HTTPS── 微信小程序
     (生产者)                        (中转 + 存储 + API)              (消费端)
```

### 0.2 开工前必须先向用户确认的信息

| # | 需要用户提供 | 用途 | 缺失时怎么办 |
|---|---|---|---|
| 1 | 一台 Linux 服务器的 SSH 访问方式（公网 IP、端口、账号、密钥或密码） | 部署后端 | **必须先问**，不要自行假设 |
| 2 | 一个已解析到该服务器的域名 | 小程序只接受 HTTPS，必须有域名 | 让用户先解析域名；中国大陆服务器还需域名 **ICP 备案** |
| 3 | 微信小程序 AppID | 小程序工程需要 | 没有就让用户去 <https://mp.weixin.qq.com> 注册并完成小程序备案 |
| 4 | 三个密钥：`AGENT_API_KEYS` / `ACCESS_PASSWORD` / `TOKEN_SECRET` | 鉴权 | 可以由你用 `openssl rand -hex 24` 生成，**生成后必须交给用户妥善保存** |
| 5 | 是否启用「知识库同步（Obsidian）」 | 1.2.0 功能，可选 | 不确定就**先不配**，不影响主体功能 |
| 6 | 是否启用「归档自动清理」 | 可选，默认关闭 | **默认保持关闭**，物理删除不可恢复 |

> 一次性问清 1~4 即可开工；5、6 可以部署完再决定。

### 0.3 安全红线（违反即停）

1. **绝不**把 `.env`、任何密钥、私钥提交到 git，也不要打印到日志或聊天记录里。
2. **升级 / 重建容器前必须先备份数据库**（见 [9.1](#91-升级标准流程)）。
3. **不要擅自开启**「归档自动清理」开关（`auto_delete_archived`）——它会物理删除归档满 N 天的消息，不可恢复。
4. 验收优先做**只读**检查；确实需要写入测试消息时，测完**立即删除**。
5. 不要改动用户服务器上与本项目无关的服务、反代或防火墙配置。
6. 不要把用户的服务器地址、域名、密钥写进任何公开位置。

### 0.4 执行顺序

```text
阶段一 后端  →  阶段二 HTTPS  →  阶段三 小程序  →  阶段四 Agent 推送
                                                        ↓
                        阶段六 全链路验收  ←  阶段五 可选能力
```

每个阶段末尾都有「本阶段验收」，**未通过不要进入下一阶段**。全部完成后，把验收结果逐项汇报给用户。

---

## 1. 这套系统是什么

**AI 收件箱**：把各种 Agent 收集到的信息，集中推送到你自己的服务器，再用微信小程序随时查看的私人信息管家。后端和数据完全自托管（FastAPI + SQLite 单文件），不依赖任何第三方服务。

### 1.1 功能一览（含最新版本能力）

| 能力 | 说明 | 版本 |
|---|---|---|
| **四分类互斥文件夹** | 未读 / 归档 / 收藏 / 知识库，一条消息只属于一个分类；收藏与知识库**严格互斥** | 1.2.0 |
| **Agent 推送** | 一行 HTTP 请求投递标题、正文（支持 Markdown）、链接、标签、结构化元数据；**推送时可直接指定落点**（`is_read` / `is_starred` / `is_knowledge`） | 1.1.0 起 |
| **批量推送** | `POST /api/inbox/batch`，默认最多 100 条 | 1.0.x |
| **搜索与筛选** | 关键词（标题+正文）、按来源、按标签、按三种状态组合筛选、分页 | 1.0.x |
| **Markdown 渲染** | 详情页用 `wemark` 组件渲染正文（标题/列表/加粗/代码块），摘要自动剥离标记 | 1.0.3 |
| **长按多选** | 四个分类都能长按进入多选，批量删除 / 批量收藏 / 批量入知识库 | 1.0.8 |
| **单条分享** | 生成随机短码 + 只读落地页，转发给微信好友；可随时撤销，默认 7 天过期 | 1.0.6 |
| **归档自动清理** | 开关打开后，每天北京时间 03:00 物理删除「归档满 N 天」的消息；未读、收藏、知识库**永不删除** | 1.0.9 |
| **Obsidian 知识库同步** | 消息移入知识库后，后端用 Webhook 通知同步服务写入 Obsidian，同步状态与文件路径回写数据库；Vault 名可在小程序设置页修改 | **1.2.0** |
| **双运行模式** | 小程序默认「演示模式」（本机 8 条示例数据，无需服务器）；在设置页验证密码后切到「远程模式」读写你的服务器 | 1.0.x |

### 1.2 关键行为口径（AI 排障时必读）

- **归档** = 已读 **且** 未标星 **且** 未入知识库（`is_read=1 AND is_starred=0 AND is_knowledge=0`）。
- `archived_at` 由后端自动维护：进入归档写当前时间，离开归档清 `NULL`；改标签/正文**不刷新**。收藏与知识库的消息 `archived_at` 恒为 `NULL`，**永不参与自动清理**。
- 收藏与知识库互斥：`PATCH` 把其中一个置 `true` 会自动把另一个清零；两者同时传 `true` 返回 `400`。
- 移出知识库**只改库内标记**，绝不删除 Obsidian 里已写入的文件，也不清空 `kb_file_path` / `kb_synced_at`。
- Token 由 `HMAC-SHA256(TOKEN_SECRET, ACCESS_PASSWORD)` 派生，**稳定不变**；改了 `TOKEN_SECRET` 或 `ACCESS_PASSWORD`，所有设备必须重新登录。

---

## 2. 获取源码

```bash
git clone https://github.com/jackoma1989/ai-inbox.git
cd ai-inbox
```

没有 git 也可以直接下载压缩包：<https://github.com/jackoma1989/ai-inbox/archive/refs/heads/main.zip>

### 2.1 目录结构

```text
ai-inbox/
├── AI_DEPLOY_GUIDE.md        # 本文档（AI 可直接执行的部署指南）
├── README.md                 # 项目简介
├── server/                   # 后端服务（部署到你的服务器）
│   ├── app/
│   │   ├── main.py           # API 接口（FastAPI，version=1.2.0）
│   │   ├── auth.py           # 认证：X-API-Key（Agent）/ Bearer token（小程序）
│   │   ├── config.py         # 配置（读 .env）
│   │   ├── database.py       # SQLite + 启动时逐列幂等迁移
│   │   ├── kb_webhook.py     # 知识库同步 Webhook（纯标准库）
│   │   ├── cleanup.py        # 归档自动清理定时任务（APScheduler）
│   │   ├── logs.py           # 统一日志
│   │   └── schemas.py        # 数据模型
│   ├── tests/                # 离线单元测试（pytest，不参与部署）
│   ├── .env.example          # 配置模板
│   ├── Dockerfile            # python:3.11-slim，已设 TZ=Asia/Shanghai
│   ├── docker-compose.yml    # 一键启动，端口 8000，数据挂载 ./data
│   └── requirements.txt      # 全部直接依赖已 == 锁定精确版本
├── miniprogram/              # 微信小程序（导入微信开发者工具）
│   ├── app.js                # 运行模式 / 服务器地址 / token
│   ├── app.json              # 7 个页面 + tabBar
│   ├── pages/                # 列表 / 详情 / 搜索 / 标签 / 登录 / 设置 / 分享
│   ├── components/wemark/    # Markdown 渲染组件（源码内置，无需 npm 构建）
│   └── utils/                # api.js（远程） + store.js（演示数据）
└── docs/
    ├── DEPLOYMENT.md         # 传统部署细节（systemd / nginx）
    └── API.md                # 完整接口契约 + Agent 推送示例
```

---

## 3. 阶段一：部署后端（Docker，推荐）

### 3.1 环境要求

- Linux 服务器（x86_64 / arm64 均可），有公网 IP，已装 Docker 与 Docker Compose（`docker compose version` 能跑通）
- 8000 端口本机可用（后面由 Nginx 转发，**不要**把 8000 直接暴露到公网）
- 约 200 MB 磁盘（镜像）+ 数据库增长空间

### 3.2 把源码放到服务器上

```bash
# 方式 A：服务器能连 GitHub
git clone https://github.com/jackoma1989/ai-inbox.git /opt/ai-inbox

# 方式 B：本地打包上传（服务器不能连外网时）
tar czf ai-inbox.tar.gz ai-inbox/server ai-inbox/docs ai-inbox/AI_DEPLOY_GUIDE.md
scp ai-inbox.tar.gz user@your-server:/opt/
ssh user@your-server "cd /opt && tar xzf ai-inbox.tar.gz"
```

下文假设工程目录为 `/opt/ai-inbox`。

### 3.3 生成密钥并写 `.env`

```bash
cd /opt/ai-inbox/server
cp .env.example .env

# 生成三个随机密钥（把输出填进 .env）
openssl rand -hex 24   # → AGENT_API_KEYS
openssl rand -hex 24   # → ACCESS_PASSWORD（小程序登录密码，可换成你更好记的强密码）
openssl rand -hex 24   # → TOKEN_SECRET
```

**必填项**：

| 配置项 | 说明 | 示例 |
|---|---|---|
| `AGENT_API_KEYS` | Agent 推送密钥，多个用英文逗号分隔；推送时作为 `X-API-Key` 请求头 | `k9f2a8c1...,m3n7x0d4...` |
| `ACCESS_PASSWORD` | 小程序登录密码（设置页「验证并连接」时输入） | `My-Strong-Pass-2026` |
| `TOKEN_SECRET` | token 签名密钥；**改它会让所有已登录设备重新登录** | `3f8b1c...` |
| `DB_PATH` | 数据库路径，Docker 下由 compose 自动设为 `/app/data/inbox.db`，**保持默认** | `./data/inbox.db` |

**可选项**（不填即用默认值，完整清单见 `server/.env.example`）：

| 配置项 | 默认 | 说明 |
|---|---|---|
| `MAX_BATCH_SIZE` | `100` | 单次批量推送上限 |
| `SHARE_TTL_DAYS` | `7` | 单条分享短码有效期（天） |
| `ARCHIVE_RETENTION_DAYS` | `7` | 归档保留天数（自动清理开关打开时生效） |
| `SCHEDULER_TIMEZONE` | `Asia/Shanghai` | 定时任务时区；**容器默认 UTC，务必显式指定** |
| `SCHEDULER_HOUR` / `SCHEDULER_MINUTE` | `3` / `0` | 每天执行时刻（北京时间 03:00） |
| `KB_SYNC_WEBHOOK_URL` | 空 | 知识库同步服务地址；**留空 = 不发任何请求** |
| `KB_SYNC_API_KEY` | 空 | 同步服务鉴权密钥，作为 `X-API-Key` 发送；日志永不打印 |
| `KB_SYNC_TIMEOUT_SEC` | `15` | Webhook 超时（秒） |
| `DEFAULT_OBSIDIAN_VAULT` | `知识库` | Obsidian Vault 默认名，可在小程序设置页覆盖 |

> **自动清理开关**与 **Vault 名称**不在 `.env` 里，而是持久化在数据库 `settings` 表，通过 `GET/PATCH /api/settings` 或小程序「设置」页切换。自动清理**默认关闭**。

### 3.4 启动

```bash
cd /opt/ai-inbox/server
docker compose up -d --build
docker compose logs -f        # Ctrl+C 退出日志，不影响容器
```

> 国内服务器拉 PyPI 慢时，可临时给 Dockerfile 的 pip 行加镜像源（只改服务器上的副本，例如 `pip install --no-cache-dir -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple`）。

数据保存在 `/opt/ai-inbox/server/data/inbox.db`（compose 已挂载 `./data:/app/data`），**容器重启 / 重建不丢数据**。

### 3.5 本阶段验收（内网）

```bash
# 1) 健康检查：应返回 {"status":"ok","service":"ai-inbox","time":"..."}
curl -s http://127.0.0.1:8000/health

# 2) 版本核对：info.version 应为 1.2.0
curl -s http://127.0.0.1:8000/openapi.json | python3 -c "import json,sys;print(json.load(sys.stdin)['info']['version'])"

# 3) 启动日志：应看到迁移与定时任务两行，且无 error / traceback
docker logs ai-inbox | tail -30
```

期望日志（关键行）：

```text
定时清理已启动：每天 03:00 (Asia/Shanghai)，下次执行时间 2026-12-10T03:00:00+08:00，保留天数 7
```

首次部署是全新库，不会打印迁移行；**升级**时才会看到 `迁移：ALTER TABLE messages ADD COLUMN ...`。

### 3.6 备选：不用 Docker（venv + systemd）

```bash
cd /opt/ai-inbox/server
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt        # 全部直接依赖已 == 锁定版本

# 调试用（前台）
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

生产用 systemd 守护（完整单元文件见 `docs/DEPLOYMENT.md`）：

```ini
# /etc/systemd/system/ai-inbox.service
[Unit]
Description=AI Inbox Service
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/ai-inbox/server
ExecStart=/opt/ai-inbox/server/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload && systemctl enable --now ai-inbox
systemctl status ai-inbox
```

> 不用 Docker 时**必须**自己在 `.env` 里显式写 `SCHEDULER_TIMEZONE=Asia/Shanghai`，否则定时任务会按宿主机时区跑。

### 3.7 数据与备份

```bash
# 在线一致性备份（推荐，容器运行中也安全）
docker exec ai-inbox python3 -c "import sqlite3,datetime; \
src=sqlite3.connect('/app/data/inbox.db'); \
dst=sqlite3.connect('/app/data/inbox.db.bak.'+datetime.datetime.now().strftime('%Y%m%d%H%M%S')); \
src.backup(dst); dst.close(); src.close()"

# 或直接复制（容器已停时）
cp /opt/ai-inbox/server/data/inbox.db /opt/ai-inbox/server/data/inbox.db.bak.$(date +%Y%m%d%H%M%S)
```

备份文件就是普通 SQLite 文件，`sqlite3 inbox.db.bak "PRAGMA integrity_check"` 应返回 `ok`。

---

## 4. 阶段二：配置 HTTPS 与反向代理

微信小程序**只接受 HTTPS**，且证书必须是**公网可信证书**（Let's Encrypt 即可），**自签证书一定失败**。

### 4.1 Nginx 反向代理

```nginx
# /etc/nginx/sites-available/ai-inbox
server {
    listen 80;
    server_name inbox.yourdomain.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name inbox.yourdomain.com;

    ssl_certificate     /etc/letsencrypt/live/inbox.yourdomain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/inbox.yourdomain.com/privkey.pem;

    # 批量推送可能带较长正文
    client_max_body_size 10m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
    }
}
```

> **关键**：反代必须原样透传 `Authorization` 与 `X-API-Key` 请求头（上面这段默认就会透传）。若网关改写/剥离这两个头，小程序会一直 401，Agent 推送会返回 `Invalid or missing X-API-Key`。

### 4.2 申请证书

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d inbox.yourdomain.com
sudo systemctl reload nginx
```

### 4.3 本阶段验收（公网）

```bash
curl -s https://inbox.yourdomain.com/health
# 期望：{"status":"ok","service":"ai-inbox","time":"..."}

# 证书链与握手
curl -sI https://inbox.yourdomain.com/health | head -1     # HTTP/2 200
```

`GET /` 返回 404 是**正常**的（纯 API 服务，没有首页）。交互式文档在 `https://inbox.yourdomain.com/docs`。

> **中国大陆注意**：域名必须完成 **ICP 备案**，否则微信公众平台添加 `request 合法域名` 时会被拒。

---

## 5. 阶段三：配置微信小程序

### 5.1 准备 AppID

到 [微信公众平台](https://mp.weixin.qq.com) 注册小程序账号（个人主体即可），拿到 **AppID**；如需正式发布还要完成**小程序备案**（与域名 ICP 备案是两件事）。

### 5.2 导入工程

1. 安装并打开 [微信开发者工具](https://developers.weixin.qq.com/miniprogram/dev/devtools/download.html)
2. 「导入项目」→ 目录选 `ai-inbox/miniprogram`
3. 填入你自己的 AppID（导入时会写进 `project.config.json` 的 `appid` 字段；公开仓库里该字段是占位值 `touristappid`，**必须改成你自己的**）

### 5.3 指定服务器地址（二选一）

| 方式 | 做法 | 特点 |
|---|---|---|
| **A. 设置页填写（推荐）** | 小程序内 ⚙ → 设置 →「服务器地址」填 `https://inbox.yourdomain.com` +「访问密码」填 `ACCESS_PASSWORD` → 点「验证并连接」 | 不用改代码，换服务器随时改 |
| **B. 预置到代码** | 编辑 `miniprogram/app.js` 的 `DEFAULT_BASE_URL = 'https://inbox.yourdomain.com'` | 打开即带地址（仍需在设置页输入密码完成连接） |

> 地址**不带路径、不带端口**。设置页填写的值优先于 `DEFAULT_BASE_URL`。
> 连接成功后 token 会持久化在手机本地，之后自动走远程模式；「切回演示模式」只清本机登录状态，不影响服务器数据。

### 5.4 配置 request 合法域名（必做）

微信公众平台 → 开发管理 → 开发设置 → **服务器域名** → `request 合法域名` → 添加 `https://inbox.yourdomain.com`。

> 本地 / 真机调试阶段可先在开发者工具「详情 → 本地设置」勾选**「不校验合法域名」**验证功能，但**发布前必须配好域名**。

### 5.5 上传与发布

| 步骤 | 做法 |
|---|---|
| 上传开发版 | 开发者工具点「上传」，填版本号与备注 |
| 设为体验版 | 公众平台「版本管理 → 开发版本 → 设为体验版」（**必须手动**，没有 API） |
| 提交审核 / 发布 | 公众平台「版本管理 → 提交审核」，通过后「发布」 |

命令行上传（可选，需要 [miniprogram-ci](https://www.npmjs.com/package/miniprogram-ci) 与上传密钥）：

```bash
npm i miniprogram-ci
node upload.js 1.2.1 "版本备注"     # 需自备 upload.js：指定 appid / projectPath / privateKeyPath
```

---

## 6. 阶段四：让 Agent 往里推送

推送接口只需要一个请求头 `X-API-Key`（值取自 `.env` 的 `AGENT_API_KEYS`）。

### 6.1 最小可用推送

```bash
curl -X POST https://inbox.yourdomain.com/api/inbox \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <你的 AGENT_API_KEYS>" \
  -d '{
    "title": "AI 周报：本周大模型动态",
    "content": "## 要点\n- OpenAI 发布新模型\n- 性能提升 **30%**",
    "source": "news-agent",
    "url": "https://example.com/ai-weekly",
    "tags": ["AI", "周报"],
    "extra": {"priority": "high"}
  }'
# 201 → {"id": 1, "message": "created"}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | string | 否 | 标题，最长 500 字 |
| `content` | string | 否 | 正文，**支持 Markdown** |
| `source` | string | 否 | 来源标识，默认 `agent` |
| `url` | string | 否 | 原文链接（详情页可复制） |
| `tags` | string[] | 否 | 标签列表 |
| `extra` | object | 否 | 任意结构化元数据 |
| `created_at` | string | 否 | 指定创建时间（ISO8601），缺省用服务器当前时间 |
| `is_read` | bool | 否 | 初始已读，默认 `false` |
| `is_starred` | bool | 否 | 初始收藏，默认 `false` |
| `is_knowledge` | bool | 否 | 初始知识库，默认 `false`；**与 `is_starred` 互斥**，同为 `true` 返回 `400` |

### 6.2 推送时直接指定落点（1.1.0+）

不用先推未读再手动 PATCH，推送时就能把消息直接放进目标分类：

| `is_read` | `is_starred` | `is_knowledge` | 落点 | `archived_at` |
|---|---|---|---|---|
| `false` | `false` | `false` | 未读 | `null` |
| `true` | `false` | `false` | 归档 | `= created_at`（立刻开始归档计时） |
| 任意 | `true` | `false` | 收藏 | `null`（永不自动清理） |
| 任意 | `false` | `true` | 知识库 | `null`（永不自动清理），并触发一次同步 Webhook |

> ⚠️ 若线上已开启自动清理，推送 `is_read=true` 且未标星未入库的消息会**立刻**进入归档计时，满 `ARCHIVE_RETENTION_DAYS` 天后被物理删除。

### 6.3 批量推送

```bash
curl -X POST https://inbox.yourdomain.com/api/inbox/batch \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <你的 AGENT_API_KEYS>" \
  -d '{"messages": [
        {"title": "第一条", "content": "正文", "tags": ["日报"]},
        {"title": "第二条", "content": "正文", "is_read": true}
      ]}'
# 201 → {"ids": [1,2], "count": 2, "message": "created"}
```

单次最多 `MAX_BATCH_SIZE`（默认 100）条，超出返回 `400`。

### 6.4 Python 封装（Agent 里直接复用）

```python
import requests

INBOX_URL = "https://inbox.yourdomain.com/api/inbox"
INBOX_KEY = "<你的 AGENT_API_KEYS>"

def push_to_inbox(title, content, source="my-agent", tags=None, url="",
                  extra=None, is_read=False, is_starred=False, is_knowledge=False):
    resp = requests.post(
        INBOX_URL,
        headers={"X-API-Key": INBOX_KEY},
        json={
            "title": title, "content": content, "source": source,
            "url": url, "tags": tags or [], "extra": extra or {},
            "is_read": is_read, "is_starred": is_starred, "is_knowledge": is_knowledge,
        },
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()["id"]

push_to_inbox("今日要闻", "## 摘要\n- 要点一\n- 要点二", tags=["新闻", "日报"])
```

### 6.5 正文 Markdown 支持

详情页用内置 `wemark` 组件渲染：标题、列表、加粗、引用、代码块都正常显示。已知限制：

- 正文里的**链接不可点**（渲染为纯文本），需要跳转请用 `url` 字段
- 正文里的**网络图片**需要另配 `downloadFile 合法域名`（默认未配）
- 代码高亮已关闭（`highlight="{{false}}"`）
- 组件 `html: true`，**只渲染你自己信任的来源**推送的内容

---

## 7. 阶段五：可选能力（自动清理 / 知识库同步 / 分享）

### 7.1 归档自动清理

- 开关**默认关闭**，由小程序「设置 → 数据清理」或 `PATCH /api/settings` 切换，状态持久化在数据库。
- 开启后，后端定时任务每天 **北京时间 03:00**（`SCHEDULER_*` 可配）物理删除同时满足以下条件的消息：
  `is_read = 1 AND is_starred = 0 AND is_knowledge = 0 AND archived_at IS NOT NULL AND archived_at <= now - ARCHIVE_RETENTION_DAYS 天`
- 被删消息的分享短码在**同一事务**内一并删除；未读、收藏、知识库的消息一律不动。
- 开关关闭时任务照常触发但**空跑**，只记一条日志。
- 日志会记录执行时间、开关状态、删除条数与被删 id 列表（不含正文）：

```bash
docker logs ai-inbox | grep -E "定时清理|自动清理|迁移"
```

### 7.2 Obsidian 知识库同步（1.2.0）

把消息移入知识库（小程序卡片 📚 / 详情页「入知识库」/ 推送时 `is_knowledge: true` / `PATCH` 传 `is_knowledge: true`）后，后端在**事务提交后**向 `KB_SYNC_WEBHOOK_URL` POST 一条 JSON（超时 `KB_SYNC_TIMEOUT_SEC`，默认 15 秒；配了 `KB_SYNC_API_KEY` 就带 `X-API-Key` 头）：

```json
{
  "message_id": 42,
  "vault_name": "知识库",
  "title": "...", "content": "...", "source": "...", "url": "...",
  "tags": [], "extra": {}, "created_at": "2026-12-07T00:00:00+00:00"
}
```

**同步服务如何回写结果**（二选一）：

| 方式 | 做法 | 结果 |
|---|---|---|
| A. 同步时直接返回 | HTTP 2xx 且响应体 `{"status": "synced", "kb_file_path": "知识库/AI/示例.md"}`（`status` 也接受 `done`，路径字段也接受 `file_path`） | 后端立即写回 `synced` + 文件路径 |
| B. 先受理、后回调 | 返回任意 2xx（如 `{"status": "accepted"}`），写完文件后调用回调接口 | 后端先保持 `pending`，回调后变 `synced` |

回调接口（需 `X-API-Key`，用 `AGENT_API_KEYS` 里的任意一个）：

```bash
curl -X PATCH https://inbox.yourdomain.com/api/agent/inbox/42/kb-sync \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <你的 AGENT_API_KEYS>" \
  -d '{"kb_sync_status":"synced","kb_vault":"知识库","kb_file_path":"知识库/AI/示例.md","kb_synced_at":"2026-12-07T01:02:03+00:00"}'
```

其它结果的处理：

| 情况 | 落库状态 |
|---|---|
| 非 2xx / 网络错误 / 超时 | `failed`，`kb_sync_error` 记脱敏截断后的原因（≤ 200 字） |
| **未配置** `KB_SYNC_WEBHOOK_URL` | **不发任何请求**，直接 `failed` +「未配置知识库同步服务地址」 |

> 同步失败只影响 `kb_sync_status`，**消息本身正常入库**。任何日志都不会打印 `KB_SYNC_API_KEY`。

**手动重试**：`POST /api/inbox/{id}/kb-sync`（Bearer token）会重置为 `pending` 并再次触发 Webhook；消息不在知识库里返回 `400`。

**Vault 名称**：默认取 `.env` 的 `DEFAULT_OBSIDIAN_VAULT`（默认「知识库」），可在小程序「设置 → Obsidian 知识库」修改（持久化在数据库）。校验规则：去首尾空白后长度 1-64，不能含 `/ \ .. : * ? " < > |` 或控制字符，不能以 `.` 开头、以 `.` 或空格结尾；不合法返回 `400`。

**最小同步服务示例**（写 Markdown 文件 + 回写状态，Python + FastAPI）：

```python
# kb_sync_service.py —— 部署在能访问 Obsidian Vault 的机器上
import os, pathlib, datetime
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

VAULT_ROOT = pathlib.Path(os.environ["VAULT_ROOT"])      # 例如 /root/obsidian-vault
SYNC_KEY   = os.environ["KB_SYNC_API_KEY"]               # 与后端 .env 保持一致
INBOX_BASE = os.environ["INBOX_BASE"]                    # 例如 https://inbox.yourdomain.com
AGENT_KEY  = os.environ["INBOX_AGENT_KEY"]               # 后端 AGENT_API_KEYS 之一

app = FastAPI()

class Payload(BaseModel):
    message_id: int
    vault_name: str
    title: str = ""
    content: str = ""
    source: str = ""
    url: str = ""
    tags: list[str] = []
    created_at: str = ""

@app.post("/kb-sync")
def kb_sync(p: Payload, x_api_key: str | None = Header(default=None, alias="X-API-Key")):
    if x_api_key != SYNC_KEY:
        raise HTTPException(status_code=401, detail="bad key")
    safe_title = "".join(c for c in (p.title or "untitled") if c not in '\\/:*?"<>|')[:80]
    rel = f"{p.vault_name}/{safe_title}.md"
    path = VAULT_ROOT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"# {p.title}\n\n> 来源：{p.source} ｜ {p.created_at}\n> 链接：{p.url}\n> 标签：{' '.join(p.tags)}\n\n{p.content}\n",
        encoding="utf-8",
    )
    # 方式 A：直接返回完成状态
    return {"status": "synced", "kb_file_path": rel}
```

### 7.3 单条消息分享

小程序详情页右下角浮球 →「生成分享链接」→「转发给好友」。接收方**无需密码**即可只读查看这一条消息的公开字段（`title` / `content` / `source` / `url` / `tags` / `created_at`）。

接口：

| 方法 | 路径 | 鉴权 | 说明 |
|---|---|---|---|
| `POST` | `/api/share` | Bearer | body `{"message_id": 42}` → `{"code","path","expires_at","ttl_days"}` |
| `GET` | `/api/share/{code}` | **无** | 短码即凭证，只返回公开字段；过期 `410`、撤销/不存在 `404` |
| `DELETE` | `/api/share/{code}` | Bearer | 撤销（保留记录便于审计） |

有效期由 `SHARE_TTL_DAYS`（默认 7 天）控制。

> ⚠️ 分享出去的卡片可被继续转发、截图；撤销只能让**链接**失效，收不回已看到的截图。未做读取限流（靠 24 字符随机码防遍历）。

---

## 8. 阶段六：全链路验收清单

先设好变量：

```bash
BASE=https://inbox.yourdomain.com
KEY=<AGENT_API_KEYS 之一>
PWD=<ACCESS_PASSWORD>
```

### 8.1 只读项（不写库，必过）

| # | 检查 | 命令 | 期望 |
|---|---|---|---|
| 1 | 健康检查 | `curl -s $BASE/health` | `{"status":"ok","service":"ai-inbox",...}` |
| 2 | 版本 | `curl -s $BASE/openapi.json \| python3 -c "import json,sys;print(json.load(sys.stdin)['info']['version'])"` | `1.2.0` |
| 3 | 无 token 被拒 | `curl -s -o /dev/null -w "%{http_code}" $BASE/api/inbox` | `401` |
| 4 | 错误 key 被拒 | `curl -s -o /dev/null -w "%{http_code}" -H "X-API-Key: wrong" -X POST $BASE/api/inbox -H "Content-Type: application/json" -d '{"title":"x"}'` | `401` |
| 5 | 密码换 token | `curl -s -X POST $BASE/api/auth/verify -H "Content-Type: application/json" -d "{\"password\":\"$PWD\"}"` | 200 + 64 位 `token` |
| 6 | 错误密码 | 同上换错密码 | `401` `Invalid password` |
| 7 | 设置读取 | `curl -s $BASE/api/settings -H "Authorization: Bearer $TOKEN"` | `{"auto_delete_archived":false,"archive_retention_days":7,"obsidian_vault_name":"知识库"}` |
| 8 | 统计 | `curl -s $BASE/api/stats -H "Authorization: Bearer $TOKEN"` | 含 `total/unread/starred/knowledge` |
| 9 | 定时任务 | `docker logs ai-inbox \| grep 定时清理` | 每天 `03:00 (Asia/Shanghai)` |
| 10 | 小程序连上 | 手机打开小程序 → 设置 → 填地址与密码 → 验证并连接 | 顶部显示「已连接自托管服务」，列表能加载 |

### 8.2 写入项（会产生测试数据，测完必须删）

| # | 检查 | 命令 | 期望 |
|---|---|---|---|
| 11 | 推送未读 | `curl -s -X POST $BASE/api/inbox -H "X-API-Key: $KEY" -H "Content-Type: application/json" -d '{"title":"验收测试","content":"**md**","tags":["验收"]}'` | `201` + `id` |
| 12 | 推送直接进归档 | 同上加 `"is_read":true` | `201`；详情 `archived_at` 非空 |
| 13 | 批量推送 | `POST /api/inbox/batch`，2 条 | `201` + `count:2` |
| 14 | 关键词搜索 | `GET $BASE/api/inbox?keyword=验收` | 命中测试消息 |
| 15 | 标星 / 入库互斥 | `PATCH $BASE/api/inbox/<id> -d '{"is_starred":true}'` 再 `-d '{"is_knowledge":true}'` | 后者自动把 `is_starred` 清零 |
| 16 | 互斥校验 | `PATCH` 同时传两个 `true` | `400` |
| 17 | 标签增删 | `POST /api/inbox/<id>/tags` / `DELETE /api/inbox/<id>/tags/验收` | 200 |
| 18 | 分享短码 | `POST $BASE/api/share -d '{"message_id":<id>}'` → 不带 token `GET /api/share/<code>` → `DELETE` 后再 GET | 201 / 200（仅 6 个公开字段）/ 404 |
| 19 | 知识库同步（若已配） | `PATCH` 置 `is_knowledge:true` → `GET /api/inbox/<id>` | `kb_sync_status` 由 `pending` 变 `synced` |
| 20 | 清理测试数据 | `DELETE $BASE/api/inbox/<id>`（逐条） | `204`；`GET /api/stats` 的 `total` 回到部署前数值 |

> 完成后向用户汇报：验收通过项数、未通过项及原因、以及**不要忘了提醒用户**「自动清理开关当前状态」与「体验版需在公众平台手动设置」。

---

## 9. 升级与数据迁移

### 9.1 升级标准流程

```bash
cd /opt/ai-inbox/server

# 1) 先备份（不可跳过）
docker exec ai-inbox python3 -c "import sqlite3,datetime; \
src=sqlite3.connect('/app/data/inbox.db'); \
dst=sqlite3.connect('/app/data/inbox.db.bak.'+datetime.datetime.now().strftime('%Y%m%d%H%M%S')); \
src.backup(dst); dst.close(); src.close()"

# 2) 拉新代码
cd /opt/ai-inbox && git pull

# 3) 重建
cd server && docker compose up -d --build

# 4) 核对
curl -s https://inbox.yourdomain.com/health
docker logs ai-inbox | tail -30
curl -s https://inbox.yourdomain.com/api/stats -H "Authorization: Bearer $TOKEN"
```

### 9.2 数据库迁移是自动的

服务启动时执行**非破坏、幂等**迁移，**不需要手动改库**：

- `migrate_db()` 用 `PRAGMA table_info(messages)` **逐列检测**，缺哪列补哪列（`ALTER TABLE ... ADD COLUMN`）。
- 1.2.0 新增 6 列：`is_knowledge` / `kb_sync_status` / `kb_vault` / `kb_file_path` / `kb_synced_at` / `kb_sync_error`，并建 `idx_messages_knowledge` 索引。
- 历史行**一律不动**：`is_knowledge` 保持 `0`，即全部留在原有分类，**不会**被自动补进知识库。
- 旧版升级到 1.0.9+ 时，会把「当前处于归档视图」的历史消息 `archived_at` 回填为各自的 `created_at`（未归档的保持 `NULL`）。
- 迁移可重复执行，日志里会打印新增了哪些列。

### 9.3 升级后必须核对

- `GET /api/settings` 的 `auto_delete_archived` 与升级前一致（**不要被默认值覆盖**）
- `GET /api/stats` 的 `total` / `unread` / `starred` 与升级前一致，`knowledge` 为 `0`
- `docker logs` 无 `error` / `traceback`
- 备份文件仍在

---

## 10. 常见问题

**Q：小程序连不上 / 请求失败？**
按顺序排查：① 域名是否加进 `request 合法域名`；② 证书是否公网可信（自签必失败）；③ 地址是否写成 `https://域名`（不带路径、不带端口）；④ 密码是否等于 `.env` 的 `ACCESS_PASSWORD`；⑤ 开发者工具是否勾了「不校验合法域名」（仅调试用）。设置页连接失败时会弹窗显示原始错误、请求地址、当前 AppID 与环境版本，按提示定位。

**Q：接口一直 401？**
- `Missing Authorization header` → 小程序/curl 没带 token
- `Invalid token` → token 与当前 `ACCESS_PASSWORD`/`TOKEN_SECRET` 不匹配（改过密钥需重新登录）
- `Invalid or missing X-API-Key` → Agent 推送密钥不对，**或反代/网关剥离了 `X-API-Key` 头**

**Q：推送成功但小程序看不到？**
确认小程序已「验证并连接」到远程模式（不是演示模式），且 `source` / `tag` 筛选没有把消息过滤掉。

**Q：`GET /` 返回 404？**
正常。纯 API 服务没有首页，用 `/health` 或 `/docs`。

**Q：定时清理没在凌晨 3 点跑？**
检查 `.env` 的 `SCHEDULER_TIMEZONE=Asia/Shanghai`（容器默认 UTC）。镜像已设 `ENV TZ=Asia/Shanghai`，调度器也显式指定时区，两者都不依赖宿主机时区。

**Q：升级到 1.2.0 后历史消息会被同步到 Obsidian 吗？**
不会。只有**主动**移入知识库才触发同步。

**Q：移出知识库会删掉 Obsidian 里的文件吗？**
不会。只改库内标记，不删文件、不清空 `kb_file_path` / `kb_synced_at`。

**Q：没配 `KB_SYNC_WEBHOOK_URL` 会怎样？**
移入知识库时**不发任何网络请求**，该消息 `kb_sync_status` 记为 `failed`（原因：未配置知识库同步服务地址）。消息本身正常入库，小程序照常可看。

**Q：数据存在哪？怎么备份？**
`server/data/inbox.db`（SQLite 单文件）。备份这一个文件即可，见 [3.7](#37-数据与备份)。

**Q：忘记 `ACCESS_PASSWORD` 怎么办？**
改 `server/.env` 里的 `ACCESS_PASSWORD` 后重启容器，然后在小程序里重新「验证并连接」。

---

## 11. 接口速查

Base URL：`https://inbox.yourdomain.com` ｜ Agent 用 `X-API-Key`，小程序用 `Authorization: Bearer <token>`。

| 分类 | 方法 | 路径 | 鉴权 | 说明 |
|---|---|---|---|---|
| 系统 | `GET` | `/health` | 无 | 健康检查 |
| 系统 | `GET` | `/docs` | 无 | Swagger UI |
| 认证 | `POST` | `/api/auth/verify` | 无 | 密码换 token |
| Agent | `POST` | `/api/inbox` | X-API-Key | 推送单条 |
| Agent | `POST` | `/api/inbox/batch` | X-API-Key | 批量推送 |
| Agent | `PATCH` | `/api/agent/inbox/{id}/kb-sync` | X-API-Key | 同步服务回调写回 |
| 小程序 | `GET` | `/api/inbox` | Bearer | 列表（`page`/`page_size`/`source`/`tag`/`keyword`/`is_read`/`is_starred`/`is_knowledge`/`sort`） |
| 小程序 | `GET` | `/api/inbox/{id}` | Bearer | 详情 |
| 小程序 | `PATCH` | `/api/inbox/{id}` | Bearer | 更新（标题/正文/标签/三种状态） |
| 小程序 | `DELETE` | `/api/inbox/{id}` | Bearer | 删除（204，同事务删分享短码） |
| 小程序 | `POST` | `/api/inbox/{id}/tags` | Bearer | 加标签 |
| 小程序 | `DELETE` | `/api/inbox/{id}/tags/{tag}` | Bearer | 删标签 |
| 小程序 | `GET` | `/api/tags` | Bearer | 标签及数量 |
| 小程序 | `GET` | `/api/stats` | Bearer | 统计（total/unread/starred/knowledge/sources/top_tags） |
| 小程序 | `GET` / `PATCH` | `/api/settings` | Bearer | 设置（自动清理开关 / 保留天数 / Vault 名） |
| 小程序 | `POST` | `/api/inbox/{id}/kb-sync` | Bearer | 重新触发知识库同步 |
| 分享 | `POST` | `/api/share` | Bearer | 生成短码 |
| 分享 | `GET` | `/api/share/{code}` | **无** | 凭短码只读查看 |
| 分享 | `DELETE` | `/api/share/{code}` | Bearer | 撤销分享 |

完整字段与响应示例见仓库 `docs/API.md`。

---

## 12. 文档维护约定

> 这一节写给**后续维护本项目的人与 AI**：改了代码就必须同步改这份文档。

### 12.1 版本标记

本文档顶部有一段 HTML 注释，是自动化校验用的**唯一依据**：

```html
<!-- ai-inbox-deploy-doc
doc_version: 1.2.1
server_version: 1.2.0
miniprogram_version: 1.2.1
updated: 2026-12-09
-->
```

### 12.2 强制同步规则

只要改动命中以下任一项，**必须在同一次提交里**更新本文档：

| 改动类型 | 必须更新本文档的内容 |
|---|---|
| 新增 / 删除 / 改名接口 | [11. 接口速查](#11-接口速查)、[6. 阶段四](#6-阶段四让-agent-往里推送) |
| 新增 / 修改 `.env` 配置项 | [3.3](#33-生成密钥并写-env) 配置表 |
| 新增功能或行为口径变化 | [1.1 功能一览](#11-功能一览含最新版本能力)、[1.2 关键行为口径](#12-关键行为口径ai-排障时必读) |
| 数据库结构变化 | [9.2 数据库迁移是自动的](#92-数据库迁移是自动的) |
| 部署方式 / 依赖变化 | [3. 阶段一](#3-阶段一部署后端docker推荐)、[9. 升级](#9-升级与数据迁移) |
| 版本号变化 | 顶部版本标记 + 全文「适用版本」 |

同时还要同步 `docs/API.md`（接口契约）与 `docs/DEPLOYMENT.md`（部署细节）。

### 12.3 自动校验

上传小程序前会自动校验文档是否过期（版本对不上直接 `[PRECHECK_FAIL]` 拒绝上传）：

```bash
node scripts/check_deploy_doc.js 1.2.1      # 校验：文档 miniprogram_version == 传入版本
node scripts/check_deploy_doc.js --all      # 同时校验 server_version == server/app/main.py 里的 version
```

### 12.4 变更记录

| 文档版本 | 日期 | 对应后端 / 小程序 | 主要变更 |
|---|---|---|---|
| 1.2.1 | 2026-12-09 | 1.2.0 / 1.2.1 | 首版 AI 可执行部署指南；小程序「部署提醒」改为指向本文档并支持一键复制链接 |
| 1.2.0 | 2026-12-07 | 1.2.0 / 1.2.0 | 知识库四分类 + Obsidian Vault 设置 + 知识库同步 Webhook（见 `docs/API.md`） |
