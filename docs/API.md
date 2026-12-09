# API 文档

> 部署与联调步骤见仓库根目录的 [`AI_DEPLOY_GUIDE.md`](../AI_DEPLOY_GUIDE.md)；本文档是接口契约与推送示例。

- **Base URL**：`https://inbox.yourdomain.com`（你的服务器域名）
- **Agent 推送接口**：请求头带 `X-API-Key: <你的密钥>`
- **小程序读取接口**：请求头带 `Authorization: Bearer <token>`

所有请求/响应均为 JSON。

---

## 一、Agent 推送接口

### POST `/api/inbox` — 推送单条消息

请求头：`X-API-Key: your-agent-key`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | string | 否 | 标题，最长 500 字 |
| `content` | string | 否 | 正文，支持 Markdown/纯文本 |
| `source` | string | 否 | 来源标识，如 `news-agent`，默认 `agent` |
| `url` | string | 否 | 原文链接 |
| `tags` | string[] | 否 | 标签列表，如 `["AI","周报"]` |
| `extra` | object | 否 | 任意结构化元数据，如 `{"priority":"high"}` |
| `created_at` | string | 否 | 指定创建时间（ISO8601），缺省用服务器当前时间 |
| `is_read` | bool | 否 | 初始已读状态，默认 `false` |
| `is_starred` | bool | 否 | 初始收藏状态，默认 `false` |
| `is_knowledge` | bool | 否 | 初始知识库状态，默认 `false`；**与 `is_starred` 互斥**，同时为 `true` 返回 `400` |

`is_read` / `is_starred` / `is_knowledge` **单条 `POST /api/inbox` 与批量 `POST /api/inbox/batch` 都支持**（批量时每条消息各自生效），推送即可直接把消息放进「未读 / 归档 / 收藏 / 知识库」对应视图，无需事后 PATCH。

归档时间规则与 PATCH 完全一致：当 `is_read = true` 且 `is_starred = false` 且 `is_knowledge = false` 时，服务端自动把 `archived_at` 设为 `created_at`（以创建时间作为归档计时起点）；标星、入知识库或未读时 `archived_at` 保持 `null` —— **收藏与知识库的消息永不参与自动清理**。

| `is_read` | `is_starred` | `is_knowledge` | 落点视图 | `archived_at` |
|---|---|---|---|---|
| `false` | `false` | `false` | 未读 | `null` |
| `true` | `false` | `false` | 归档 | `= created_at` |
| `false` | `true` | `false` | 收藏 | `null` |
| `true` | `true` | `false` | 收藏 | `null` |
| 任意 | `false` | `true` | 知识库 | `null` |

推送时 `is_knowledge = true` 会额外写入 `kb_sync_status = "pending"`、`kb_vault = <当前 Vault 名>`，并在事务提交后由后台任务向同步服务发起一次 Webhook。

**curl 示例**

```bash
curl -X POST https://inbox.yourdomain.com/api/inbox \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-agent-key" \
  -d '{
    "title": "AI 周报：本周大模型动态",
    "content": "OpenAI 发布新模型，性能提升 30%。",
    "source": "news-agent",
    "url": "https://example.com/ai-weekly",
    "tags": ["AI", "周报"],
    "extra": {"priority": "high"}
  }'
```

响应 `201`：`{"id": 1, "message": "created"}`

**Python 示例（Agent 里直接复用）**

```python
import requests

def push_to_inbox(title, content, source="my-agent", tags=None, url="", extra=None):
    requests.post(
        "https://inbox.yourdomain.com/api/inbox",
        headers={"X-API-Key": "your-agent-key"},
        json={
            "title": title, "content": content, "source": source,
            "url": url, "tags": tags or [], "extra": extra or {},
        },
    )

push_to_inbox("今日要闻", "内容摘要...", tags=["新闻", "日报"])
```

### POST `/api/inbox/batch` — 批量推送

请求体：`{"messages": [ <单条消息对象>, ... ]}`，最多 `MAX_BATCH_SIZE` 条（默认 100）。

响应 `201`：`{"ids": [1,2,3], "count": 3, "message": "created"}`

---

## 二、小程序读取接口

请求头：`Authorization: Bearer <token>`

### POST `/api/auth/verify` — 密码换 token（无需 token）

```json
{ "password": "你的访问密码" }
```
响应：`{"token": "xxx", "message": "ok"}`，token 稳定不变，可长期存本地。

### GET `/api/inbox` — 消息列表

Query 参数（均可选）：

| 参数 | 说明 | 示例 |
|---|---|---|
| `page` | 页码，从 1 开始 | `1` |
| `page_size` | 每页数量，1~100 | `20` |
| `source` | 按来源精确筛选 | `news-agent` |
| `tag` | 按标签筛选 | `AI` |
| `keyword` | 在标题和正文搜索 | `大模型` |
| `is_read` | 已读状态 | `true` / `false` |
| `is_starred` | 收藏状态 | `true` / `false` |
| `is_knowledge` | 知识库状态 | `true` / `false` |
| `sort` | 时间排序 `desc`/`asc` | `desc` |

响应：
```json
{
  "total": 42, "page": 1, "page_size": 20,
  "items": [
    {
      "id": 1, "title": "...", "content": "...", "source": "news-agent",
      "url": "...", "tags": ["AI"], "extra": {},
      "is_read": false, "is_starred": false, "is_knowledge": false,
      "archived_at": null,
      "kb_sync_status": null, "kb_vault": null, "kb_file_path": null,
      "kb_synced_at": null, "kb_sync_error": null,
      "created_at": "2026-12-02T07:58:04+00:00",
      "updated_at": "2026-12-02T07:58:04+00:00"
    }
  ]
}
```

**关于 `archived_at`（归档时间）**

「已归档」= 已读、未标星且未入知识库（`is_read = true` 且 `is_starred = false` 且 `is_knowledge = false`），与小程序四分类口径一致。`archived_at` 由后端自动维护：

| 场景 | `archived_at` |
|---|---|
| 进入归档（未读 → 已读且未标星未入库；或已读状态下取消标星 / 出知识库） | 写入当前时间 |
| 离开归档（标星 / 入知识库 / 取消已读） | 清为 `null`，再次进入归档重新计时 |
| 其它更新（标签 / 正文 / url / source / extra） | **不刷新** |
| 收藏（`is_starred = true`）或知识库（`is_knowledge = true`）的消息 | 保持 `null`，永不参与自动清理 |

**关于知识库字段**

| 字段 | 说明 |
|---|---|
| `is_knowledge` | 是否在知识库里；与 `is_starred` **严格互斥** |
| `kb_sync_status` | `pending`（同步中）/ `synced`（已同步）/ `failed`（同步失败）/ `null`（未入过库） |
| `kb_vault` | 同步目标 Obsidian Vault 名 |
| `kb_file_path` | 同步服务写回的文件路径 |
| `kb_synced_at` | 同步完成时间 |
| `kb_sync_error` | 失败原因（已脱敏，最多 200 字） |

`PATCH /api/inbox/{id}` 传 `is_knowledge: true` 会自动把 `is_starred` 清零（反之亦然）；两者同时传 `true` 返回 `400`。刚移入知识库时置 `kb_sync_status = "pending"` 并触发一次同步；移出知识库只改库内标记，**不会删除 Obsidian 里的文件，也不清空已有的 `kb_file_path` / `kb_synced_at`**。

### 其他接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/inbox/{id}` | 消息详情 |
| `PATCH` | `/api/inbox/{id}` | 更新（可传 `title`/`content`/`tags`/`is_read`/`is_starred`/`is_knowledge` 等） |
| `DELETE` | `/api/inbox/{id}` | 删除消息（响应 204），同一事务内一并删除该消息的分享短码 |
| `POST` | `/api/inbox/{id}/tags` | 添加标签，body `{"tag":"重要"}` |
| `DELETE` | `/api/inbox/{id}/tags/{tag}` | 移除标签 |
| `GET` | `/api/tags` | 所有标签及数量 `[{"name":"AI","count":5}]` |
| `GET` | `/api/stats` | 统计：总数/未读/收藏/知识库/来源分布/热门标签 |
| `GET` | `/api/settings` | 读取服务端设置 |
| `PATCH` | `/api/settings` | 更新服务端设置 |
| `GET` | `/health` | 健康检查（无需认证） |

---

## 二之二、知识库同步接口

### POST `/api/inbox/{id}/kb-sync` — 重新触发同步（需 Bearer token）

消息必须在知识库里，否则返回 `400 {"detail":"Message is not in knowledge base"}`；不存在返回 `404`。
服务端会把 `kb_sync_status` 重置为 `pending`、清空 `kb_sync_error`，然后由后台任务再次向同步服务发起 Webhook。
**不刷新 `archived_at`。** 响应为更新后的 `MessageOut`。

```bash
curl -X POST https://inbox.yourdomain.com/api/inbox/42/kb-sync \
  -H "Authorization: Bearer <token>"
```

### PATCH `/api/agent/inbox/{id}/kb-sync` — 同步服务回调写回（需 `X-API-Key`）

供同步服务在写完 Obsidian 文件后回写结果。**不刷新 `archived_at`。**

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `kb_sync_status` | string | 是 | `pending` / `synced` / `failed` |
| `kb_vault` | string | 否 | Vault 名，最长 64 |
| `kb_file_path` | string | 否 | 文件路径，最长 500 |
| `kb_synced_at` | string | 否 | 同步完成时间，最长 64 |
| `kb_sync_error` | string | 否 | 失败原因，最长 500 |

未传（`null`）的字段不改动；`kb_sync_status = "synced"` 且未传 `kb_sync_error` 时，会显式清空上一次的错误信息。

```bash
curl -X PATCH https://inbox.yourdomain.com/api/agent/inbox/42/kb-sync \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-agent-key" \
  -d '{"kb_sync_status":"synced","kb_vault":"知识库","kb_file_path":"知识库/AI与工程/示例.md","kb_synced_at":"2026-12-07T01:02:03+00:00"}'
```

### 后端 → 同步服务的 Webhook

消息移入知识库（推送时 `is_knowledge = true`，或 `PATCH` 把它从 `false` 改为 `true`）后，后端在**事务提交之后**用标准库 `urllib.request` POST 一条 JSON 到 `KB_SYNC_WEBHOOK_URL`（超时 `KB_SYNC_TIMEOUT_SEC`，默认 15 秒；若配置了 `KB_SYNC_API_KEY` 则带 `X-API-Key` 请求头）：

```json
{
  "message_id": 42,
  "vault_name": "知识库",
  "title": "...", "content": "...", "source": "...", "url": "...",
  "tags": [], "extra": {}, "created_at": "2026-12-07T00:00:00+00:00"
}
```

| 结果 | 落库状态 |
|---|---|
| 2xx 且响应体显式 `status` ∈ (`done`, `synced`) 并带 `kb_file_path` / `file_path` | 直接写回 `synced` + 文件路径 |
| 其它 2xx | 保持 `pending`，等同步服务回调 |
| 非 2xx / 网络错误 / 超时 | `failed`，`kb_sync_error` 记脱敏截断后的原因（≤ 200 字） |
| 未配置 `KB_SYNC_WEBHOOK_URL` | 不发任何请求，直接 `failed` + `未配置知识库同步服务地址` |

同步失败只影响 `kb_sync_status`，**不影响消息本身入库**。任何日志都不会打印 `KB_SYNC_API_KEY`。

---

## 三、服务端设置

设置持久化在后端 SQLite（`settings` 表），**换设备 / 重装小程序后状态一致**。沿用 `Authorization: Bearer <token>` 鉴权。

### GET `/api/settings`

响应 `200`：

```json
{ "auto_delete_archived": false, "archive_retention_days": 7, "obsidian_vault_name": "知识库" }
```

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `auto_delete_archived` | bool | `false` | 是否自动删除归档满 N 天（默认 7 天）的消息 |
| `archive_retention_days` | int | `7` | 归档消息自动清理的保留天数，反映服务端 `ARCHIVE_RETENTION_DAYS` 配置（只读，改服务端 `.env` 后生效） |
| `obsidian_vault_name` | string | `知识库` | Obsidian 知识库 Vault 名称；未设置时取服务端 `DEFAULT_OBSIDIAN_VAULT` |

### PATCH `/api/settings`

请求体（字段可选，未传的保持不变）：

```json
{ "auto_delete_archived": true, "obsidian_vault_name": "我的知识库" }
```

响应 `200`：更新后的完整设置，形状同 `GET`。

```json
{ "auto_delete_archived": true, "archive_retention_days": 7, "obsidian_vault_name": "我的知识库" }
```

`archive_retention_days` 同样会随响应返回（值取自服务端 `ARCHIVE_RETENTION_DAYS`，默认 `7`），小程序据此动态展示「归档超过 N 天」的文案。

`obsidian_vault_name` 会被服务端校验：去掉首尾空白后长度需在 1-64 之间，且不能包含 `/` `\` `..` `:` `*` `?` `"` `<` `>` `|` 或 ASCII 控制字符，也不能以 `.` 开头或以 `.` / 空格结尾。不合法时返回 `400`，`detail` 为：

```json
{ "detail": "Obsidian Vault 名称不合法：不能包含路径分隔符或特殊字符，且长度需在 1-64 之间" }
```

```bash
curl -X PATCH https://inbox.yourdomain.com/api/settings \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"obsidian_vault_name":"我的知识库"}'
```

### 自动清理行为

- 后端定时任务默认**北京时间每天 03:00** 执行一次（`SCHEDULER_TIMEZONE` / `SCHEDULER_HOUR` / `SCHEDULER_MINUTE` 可配，保留天数 `ARCHIVE_RETENTION_DAYS` 默认 7）。
- 开关**关闭**时任务照常触发但空跑，**不删除任何数据**，只记一条日志。
- 开关**开启**时，只物理删除同时满足以下条件的消息（不可恢复）：
  `is_read = 1 AND is_starred = 0 AND is_knowledge = 0 AND archived_at IS NOT NULL AND archived_at <= now - 7 天`；
  被删消息的分享短码在同一事务内一并删除。未读、收藏、知识库、无归档时间的消息一律不动。
- 日志（`docker logs`）会记录执行时间、开关状态、删除条数与被删 id 列表（不含正文）。

交互式 API 文档：服务启动后访问 `http://服务器:8000/docs`（Swagger UI，可在线调试）。
