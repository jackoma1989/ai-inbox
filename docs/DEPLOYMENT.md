# 部署指南

> 想要一份**可以直接交给 AI 助手执行**的完整部署说明（含分阶段验收清单），见仓库根目录的
> [`AI_DEPLOY_GUIDE.md`](../AI_DEPLOY_GUIDE.md)。本文档保留传统部署细节（systemd / nginx / 常见问题）。

## 一、后端部署到你的服务器

> **快捷方式：Docker 一键部署**（推荐，免去 Python 环境配置）：
> ```bash
> cd server
> cp .env.example .env && vim .env       # 先配置密钥
> docker compose up -d --build            # 启动
> docker compose logs -f                  # 查看日志
> ```
> 数据保存在 `server/data/inbox.db`，容器重启不丢失。若用 Docker，`DB_PATH` 会被 compose 自动设为容器内路径，无需手动改。
>
> 以下为不使用 Docker 的传统部署方式。

### 1. 环境要求

- Linux 服务器（有公网 IP），Python 3.10+
- 一个域名 + SSL 证书（微信小程序要求 HTTPS）— 可用 Nginx + Let's Encrypt 免费证书

### 2. 上传代码并安装依赖

```bash
# 把 server/ 目录上传到服务器，例如 /opt/ai-inbox/server
cd /opt/ai-inbox/server
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

> **依赖版本说明**：`server/requirements.txt` 中的全部直接依赖均已使用 `==` 锁定到已验证的精确版本（`fastapi==0.165.1`、`uvicorn[standard]==0.55.0`、`python-dotenv==1.2.4`、`pydantic==2.14.4`、`apscheduler==3.11.3`、`tzdata==2026.6`），避免重建镜像或重装环境时发生依赖漂移。

### 3. 配置 `.env`

```bash
cp .env.example .env
vim .env
```

**必须修改这几项**：

| 配置项 | 说明 | 示例 |
|---|---|---|
| `AGENT_API_KEYS` | Agent 推送密钥，多个用逗号分隔，生成随机长字符串 | `k9f2a...,m3n7x...` |
| `ACCESS_PASSWORD` | 小程序登录密码 | `my-secret-2024` |
| `TOKEN_SECRET` | token 签名密钥，随机长字符串，改后所有设备需重新登录 | `random-long-string` |
| `DB_PATH` | 数据库位置，默认 `./data/inbox.db` | 保持默认即可 |

**可选配置（归档自动清理）**，不填即用默认值：

| 配置项 | 默认 | 说明 |
|---|---|---|
| `ARCHIVE_RETENTION_DAYS` | `7` | 归档满多少天后（开关开启时）物理删除 |
| `SCHEDULER_TIMEZONE` | `Asia/Shanghai` | 定时任务时区。容器默认 UTC，务必显式指定，否则「凌晨 3 点」会差 8 小时 |
| `SCHEDULER_HOUR` | `3` | 每天执行的小时 |
| `SCHEDULER_MINUTE` | `0` | 每天执行的分钟 |

**可选配置（知识库同步，1.2.0）**，不填即用默认值：

| 配置项 | 默认 | 说明 |
|---|---|---|
| `KB_SYNC_WEBHOOK_URL` | 空 | 同步服务地址。**留空 = 不发任何请求**，移入知识库的消息直接记 `kb_sync_status = failed`（消息本身正常入库） |
| `KB_SYNC_API_KEY` | 空 | 同步服务鉴权用，作为 `X-API-Key` 请求头发送；留空则不带该头。**任何日志都不会打印它** |
| `KB_SYNC_TIMEOUT_SEC` | `15` | Webhook 超时（秒） |
| `DEFAULT_OBSIDIAN_VAULT` | `知识库` | Obsidian Vault 名称默认值；可在小程序「设置 → Obsidian 知识库」里覆盖（持久化在数据库 `settings` 表） |

> 开关与 Vault 名称本身**不在** `.env` 里，而是持久化在数据库（`settings` 表），通过 `GET/PATCH /api/settings` 或小程序「设置」页切换；自动清理开关默认**关闭**。

> Webhook 只用标准库 `urllib.request` / `urllib.error`，**不新增任何第三方依赖**，`requirements.txt` 保持不变。

生成随机密钥可用：`openssl rand -hex 24`

### 4. 启动服务

开发调试（前台）：
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

生产环境用 systemd 守护，创建 `/etc/systemd/system/ai-inbox.service`：

```ini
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
systemctl daemon-reload
systemctl enable --now ai-inbox
systemctl status ai-inbox   # 确认 running
```

### 5. 配置 HTTPS + Nginx 反向代理

小程序只接受 HTTPS 请求。用 Nginx 把 `https://你的域名` 转发到本地 8000 端口：

```nginx
server {
    listen 443 ssl;
    server_name inbox.yourdomain.com;

    ssl_certificate     /etc/letsencrypt/live/inbox.yourdomain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/inbox.yourdomain.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

用 certbot 申请免费证书：

```bash
sudo apt install certbot python3-certbot-nginx
sudo certbot --nginx -d inbox.yourdomain.com
```

验证：`curl https://inbox.yourdomain.com/health` 应返回 `{"status":"ok",...}`。

---

## 二、微信小程序配置

### 1. 注册小程序

到 [微信公众平台](https://mp.weixin.qq.com) 注册一个小程序账号（个人主体即可），拿到 **AppID**。

### 2. 导入项目

1. 打开 [微信开发者工具](https://developers.weixin.qq.com/miniprogram/dev/devtools/download.html)
2. 选择「导入项目」，目录选 `ai-inbox/miniprogram`
3. 填入你自己的 AppID
4. 在 `miniprogram/app.js` 第一行区域，把 `baseUrl` 改成你的 HTTPS 域名：

```js
baseUrl: 'https://inbox.yourdomain.com',
```

### 3. 配置合法域名

在微信公众平台 → 开发管理 → 开发设置 → **服务器域名** → `request合法域名` 中，添加 `https://inbox.yourdomain.com`。

> 本地调试时，可在微信开发者工具「详情 → 本地设置」勾选「不校验合法域名」，先不改域名也能调试。

### 4. 登录使用

编译运行后，输入 `.env` 里配置的 `ACCESS_PASSWORD` 即可进入收件箱。

### 5. 发布

开发完成后，在微信开发者工具点「上传」，再到微信公众平台提交审核，审核通过后即可发布。

---

## 常见问题

**Q: 推送了消息但小程序看不到？**
确认小程序已登录、服务器地址正确、`X-API-Key` 与 `AGENT_API_KEYS` 匹配。可用 `curl` 直接调 `/api/inbox` 验证后端。

**Q: 真机预览请求失败？**
检查域名是否配置了 request 合法域名，且证书有效（不能是自签证书）。

**Q: 数据存在哪里？**
`server/data/inbox.db`（SQLite 单文件），定期备份这个文件即可。

**Q: 归档自动清理什么时候跑？怎么确认它跑的是北京时间 03:00？**
启动日志里会打印一行「定时清理已启动：每天 03:00 (Asia/Shanghai)，下次执行时间 …」。
Docker 部署时镜像已带 `ENV TZ=Asia/Shanghai`，调度器也显式指定 `timezone="Asia/Shanghai"`，两者都不依赖宿主机时区。
确认方式：

```bash
docker logs ai-inbox | grep -E "定时清理|自动清理|迁移"
```

**Q: 升级到带自动清理的版本，需要手动改数据库吗？**
不需要。服务启动时自动执行**非破坏性迁移**：给 `messages` 补 `archived_at` 列，并把「当前处于归档视图（已读且未标星）」的历史消息回填为各自的 `created_at`；未归档的消息保持 `NULL`（永不参与清理）。迁移幂等，可重复执行。

**Q: 升级到 1.2.0（知识库）需要手动改数据库吗？**
同样不需要。`migrate_db()` 通过 `PRAGMA table_info(messages)` **逐列检测**，分别补齐
`is_knowledge` / `kb_sync_status` / `kb_vault` / `kb_file_path` / `kb_synced_at` / `kb_sync_error` 六列，
并建 `idx_messages_knowledge` 索引。

- 迁移是**逐列独立判断**的：即使旧库早已有 `archived_at`，新列也会被补齐（不能把新列挂在 `archived_at` 判断下）。
- 只做 `ADD COLUMN`，**不改动任何历史行的数据**：所有历史消息的 `is_knowledge` 保持 `0`，即全部留在原有分类里，**不会**被自动补进知识库。
- 幂等，可重复执行。

**Q: 1.2.0 升级后历史消息会被自动同步到 Obsidian 吗？**
不会。历史消息 `is_knowledge = 0`、`kb_sync_status = null`，只有你**主动**把某条消息移入知识库（小程序卡片上的「入库」按钮 / 详情页「入知识库」/ `PATCH` 传 `is_knowledge: true`）时才会触发同步。

**Q: 移出知识库会删掉 Obsidian 里的文件吗？**
不会。`is_knowledge` 从 `true` 改为 `false` 只改库内标记，**绝不删除 Obsidian 文件**，也不清空已有的 `kb_file_path` / `kb_synced_at`。

**Q: 没配 `KB_SYNC_WEBHOOK_URL` 会怎样？**
移入知识库时后端**不会发出任何网络请求**，直接把该消息的 `kb_sync_status` 记为 `failed`、`kb_sync_error` 记为「未配置知识库同步服务地址」。消息本身正常入库，小程序仍可正常浏览。

**Q: 升级前要注意什么？**
先备份数据库再重建容器：

```bash
cp data/inbox.db data/inbox.db.bak.$(date +%Y%m%d%H%M%S)
docker compose up -d --build
```

升级后建议核对：开关默认为关（`GET /api/settings` 返回 `false`）、`obsidian_vault_name` 默认「知识库」、消息总数与归档条数未减少、`GET /api/stats` 的 `knowledge` 为 `0`（历史零变动）。
