"""AI Inbox Server - FastAPI 应用入口"""
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware

from . import bark_notify
from . import cleanup
from . import database as db
from . import kb_webhook
from .auth import check_password, require_agent_key, require_user_token
from .config import settings
from .database import utcnow
from .logs import get_logger
from .schemas import (
    AuthRequest,
    AuthResponse,
    BatchCreate,
    KbSyncCallback,
    MessageCreate,
    MessageListOut,
    MessageOut,
    MessageUpdate,
    SettingsOut,
    SettingsUpdate,
    ShareCreate,
    ShareOut,
    SharedMessageOut,
    StatsOut,
    TagOp,
)

logger = get_logger("api")

app = FastAPI(
    title="AI Inbox API",
    description="个人 AI 收件箱后端服务：接收 Agent 推送，提供查询/筛选/标签/搜索接口",
    version="1.2.0",
)

# CORS：小程序不受浏览器 CORS 限制，此处仅为浏览器调试便利
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    db.init_db()
    cleanup.start_scheduler()


@app.on_event("shutdown")
def on_shutdown() -> None:
    cleanup.stop_scheduler()


def get_message_or_404(conn, message_id: int) -> dict:
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Message not found")
    return db.row_to_dict(row)


# 未读数口径：与小程序「未读」文件夹、/api/stats 完全一致（is_read = 0）。
# 后端四分类互斥逻辑见 database.py 的 ARCHIVED_SQL 注释；此处直接复用 stats 现成查询，
# 不另起口径（不额外排除 is_starred / is_knowledge）。
UNREAD_SQL = "SELECT COUNT(*) FROM messages WHERE is_read = 0"


def _count_unread(conn) -> int:
    """复用 /api/stats 的现成 count 查询，返回当前未读数（整数）"""
    return int(conn.execute(UNREAD_SQL).fetchone()[0])


# ---------------------------------------------------------------------------
# 健康检查 & 认证
# ---------------------------------------------------------------------------

@app.get("/health", tags=["system"])
def health() -> dict:
    return {"status": "ok", "service": "ai-inbox", "time": utcnow()}


@app.post("/api/auth/verify", response_model=AuthResponse, tags=["auth"])
def verify_password(req: AuthRequest) -> AuthResponse:
    """小程序用访问密码换取 token"""
    token = check_password(req.password)
    if not token:
        raise HTTPException(status_code=401, detail="Invalid password")
    return AuthResponse(token=token)


# ---------------------------------------------------------------------------
# Agent 推送接口（需 X-API-Key）
# ---------------------------------------------------------------------------

def insert_message(conn, msg: MessageCreate, vault_name: str | None = None) -> tuple[int, str | None]:
    """插入一条消息，返回 (消息 id, 知识库 Vault 名或 None)。

    vault_name 仅在 msg.is_knowledge 为 True 时有值，供调用方在**事务提交后**
    触发知识库同步（BackgroundTasks）。
    """
    if msg.is_starred and msg.is_knowledge:
        raise HTTPException(
            status_code=400, detail="is_starred and is_knowledge are mutually exclusive"
        )
    created_at = msg.created_at or utcnow()
    is_read = 1 if msg.is_read else 0
    is_starred = 1 if msg.is_starred else 0
    is_knowledge = 1 if msg.is_knowledge else 0
    # 与 1.0.9 状态机一致：推送即直接落归档视图（已读、未标星、未入知识库）则用 created_at
    # 作为归档计时起点；标星 / 入知识库 / 未读则 archived_at 为 None —— 收藏与知识库永不自动删除。
    archived_at = (
        created_at if (msg.is_read and not msg.is_starred and not msg.is_knowledge) else None
    )
    kb_sync_status: str | None = None
    kb_vault: str | None = None
    kb_sync_error: str | None = None
    if msg.is_knowledge:
        vault_name = vault_name or db.get_obsidian_vault_name(conn)
        kb_sync_status = "pending"
        kb_vault = vault_name
        kb_sync_error = None
    else:
        vault_name = None
    cur = conn.execute(
        """
        INSERT INTO messages (title, content, source, url, tags, extra,
                             is_read, is_starred, is_knowledge,
                             kb_sync_status, kb_vault, kb_sync_error,
                             archived_at, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            msg.title,
            msg.content,
            msg.source,
            msg.url,
            json.dumps(msg.tags, ensure_ascii=False),
            json.dumps(msg.extra, ensure_ascii=False),
            is_read,
            is_starred,
            is_knowledge,
            kb_sync_status,
            kb_vault,
            kb_sync_error,
            archived_at,
            created_at,
            created_at,
        ),
    )
    return cur.lastrowid, vault_name


@app.post("/api/inbox", status_code=status.HTTP_201_CREATED, tags=["agent"])
def push_message(
    msg: MessageCreate,
    background_tasks: BackgroundTasks,
    _: None = Depends(require_agent_key),
) -> dict:
    """推送单条消息（Agent 调用）"""
    with db.get_conn() as conn:
        msg_id, vault_name = insert_message(conn, msg)
        data = get_message_or_404(conn, msg_id) if msg.is_knowledge else None
        # 同一事务内读取「入库后」的未读数，口径与 /api/stats 一致
        unread = _count_unread(conn)
    # 事务提交后再触发同步：后台任务必须读到已落库的行
    if msg.is_knowledge and data is not None:
        background_tasks.add_task(kb_webhook.trigger_kb_sync, data, vault_name)
    # 入库成功后再同步 Bark 角标：badge = 入库后的未读数。守护线程异步推送，
    # 不阻塞响应；写库失败时异常直接抛出，根本走不到这一行 —— 失败绝不推角标。
    bark_notify.notify_new_message(msg.source, msg.extra, unread)
    return {"id": msg_id, "message": "created"}


@app.post("/api/inbox/batch", status_code=status.HTTP_201_CREATED, tags=["agent"])
def push_batch(
    batch: BatchCreate,
    background_tasks: BackgroundTasks,
    _: None = Depends(require_agent_key),
) -> dict:
    """批量推送消息（Agent 调用）"""
    if len(batch.messages) > settings.MAX_BATCH_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"Batch size exceeds limit of {settings.MAX_BATCH_SIZE}",
        )
    ids = []
    kb_tasks: list[tuple[dict, str | None]] = []
    with db.get_conn() as conn:
        for msg in batch.messages:
            msg_id, vault_name = insert_message(conn, msg)
            ids.append(msg_id)
            if msg.is_knowledge:
                kb_tasks.append((get_message_or_404(conn, msg_id), vault_name))
        # 全部入库后读一次「入库后」的未读数：一次请求只推一次，不逐条算
        unread = _count_unread(conn)
    for data, vault_name in kb_tasks:
        background_tasks.add_task(kb_webhook.trigger_kb_sync, data, vault_name)
    # 批量：一次请求最多发一条，badge = 入库后的未读数（同样只在事务提交后发）
    bark_notify.notify_batch([(m.source, m.extra) for m in batch.messages], unread)
    return {"ids": ids, "count": len(ids), "message": "created"}


# ---------------------------------------------------------------------------
# 小程序查询接口（需 Bearer token）
# ---------------------------------------------------------------------------

@app.get("/api/inbox", response_model=MessageListOut, tags=["inbox"])
def list_messages(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    source: str | None = Query(None, description="按来源筛选"),
    tag: str | None = Query(None, description="按标签筛选"),
    keyword: str | None = Query(None, description="在标题和正文中搜索关键词"),
    is_read: bool | None = Query(None, description="按已读状态筛选"),
    is_starred: bool | None = Query(None, description="按收藏状态筛选"),
    is_knowledge: bool | None = Query(None, description="按知识库状态筛选"),
    sort: str = Query("desc", pattern="^(asc|desc)$", description="按时间排序 desc/asc"),
    _: None = Depends(require_user_token),
) -> MessageListOut:
    """消息列表，支持分页、筛选与搜索"""
    conditions: list[str] = []
    params: list[Any] = []

    if source:
        conditions.append("source = ?")
        params.append(source)
    if tag:
        conditions.append("tags LIKE ?")
        params.append(f'%"{tag}"%')
    if is_read is not None:
        conditions.append("is_read = ?")
        params.append(1 if is_read else 0)
    if is_starred is not None:
        conditions.append("is_starred = ?")
        params.append(1 if is_starred else 0)
    if is_knowledge is not None:
        conditions.append("is_knowledge = ?")
        params.append(1 if is_knowledge else 0)
    if keyword:
        conditions.append("(title LIKE ? OR content LIKE ?)")
        kw = f"%{keyword}%"
        params.extend([kw, kw])

    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    order = "ASC" if sort == "asc" else "DESC"

    with db.get_conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM messages {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM messages {where} ORDER BY created_at {order}, id {order} LIMIT ? OFFSET ?",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()

    items = [MessageOut(**db.row_to_dict(r)) for r in rows]
    return MessageListOut(total=total, page=page, page_size=page_size, items=items)


@app.get("/api/inbox/{message_id}", response_model=MessageOut, tags=["inbox"])
def get_message(message_id: int, _: None = Depends(require_user_token)) -> MessageOut:
    """消息详情"""
    with db.get_conn() as conn:
        data = get_message_or_404(conn, message_id)
    return MessageOut(**data)


@app.patch("/api/inbox/{message_id}", response_model=MessageOut, tags=["inbox"])
def update_message(
    message_id: int,
    payload: MessageUpdate,
    background_tasks: BackgroundTasks,
    _: None = Depends(require_user_token),
) -> MessageOut:
    """更新消息（已读/收藏/知识库/标签/内容等）

    归档时间维护规则（方案 A）：
    - 进入归档视图（已读、未标星、未入知识库）→ archived_at = now
    - 离开归档视图（标星 / 入知识库 / 取消已读）→ archived_at = NULL，再次进入重新计时
    - 其它 PATCH（标签 / 正文 / url / source / extra）一律不刷新 archived_at

    收藏与知识库严格互斥：显式把其中一个置 true 时自动清零另一个。
    刚移入知识库时置 kb_sync_status='pending'，事务提交后由后台任务触发同步。
    """
    if payload.is_starred is True and payload.is_knowledge is True:
        raise HTTPException(
            status_code=400, detail="is_starred and is_knowledge are mutually exclusive"
        )

    fields: dict[str, Any] = {}
    for key in ("title", "content", "source", "url", "is_read"):
        value = getattr(payload, key)
        if value is not None:
            fields[key] = int(value) if isinstance(value, bool) else value
    if payload.tags is not None:
        fields["tags"] = json.dumps(payload.tags, ensure_ascii=False)
    if payload.extra is not None:
        fields["extra"] = json.dumps(payload.extra, ensure_ascii=False)

    # 互斥落实：置 true 的一方赢，另一方强制清零
    if payload.is_knowledge is True:
        fields["is_knowledge"] = 1
        fields["is_starred"] = 0
    elif payload.is_starred is True:
        fields["is_starred"] = 1
        fields["is_knowledge"] = 0
    else:
        if payload.is_starred is not None:
            fields["is_starred"] = int(payload.is_starred)
        if payload.is_knowledge is not None:
            fields["is_knowledge"] = int(payload.is_knowledge)

    entering_kb = False
    vault_name: str | None = None
    # 只有 is_read 变化才改变未读数；其它 PATCH 不查库、不推角标
    should_sync_badge = "is_read" in fields
    unread: int | None = None

    with db.get_conn() as conn:
        before = get_message_or_404(conn, message_id)

        if not fields:
            return MessageOut(**before)

        # 只在「进入 / 离开归档视图」时改 archived_at
        new_read = bool(fields.get("is_read", before["is_read"]))
        new_starred = bool(fields.get("is_starred", before["is_starred"]))
        new_knowledge = bool(fields.get("is_knowledge", before["is_knowledge"]))
        was_archived = (
            bool(before["is_read"])
            and not bool(before["is_starred"])
            and not bool(before["is_knowledge"])
        )
        now_archived = new_read and not new_starred and not new_knowledge
        if now_archived and not was_archived:
            fields["archived_at"] = utcnow()
        elif was_archived and not now_archived:
            fields["archived_at"] = None

        # 新移入知识库：重置同步状态，提交后触发 Webhook
        entering_kb = new_knowledge and not bool(before["is_knowledge"])
        if entering_kb:
            vault_name = db.get_obsidian_vault_name(conn)
            fields["kb_sync_status"] = "pending"
            fields["kb_vault"] = vault_name
            fields["kb_sync_error"] = None
        # 从知识库移出：只改库内标记，绝不删 Obsidian，也不清空 kb_file_path / kb_synced_at

        fields["updated_at"] = utcnow()
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = [*fields.values(), message_id]

        conn.execute(f"UPDATE messages SET {set_clause} WHERE id = ?", values)
        data = get_message_or_404(conn, message_id)
        if should_sync_badge:
            # 同一事务内读更新后的未读数；一个请求只算一次、只推一次
            unread = _count_unread(conn)

    if should_sync_badge and unread is not None:
        # 单条标记已读/未读后同步角标（值未变则由 bark_notify 内部去重）
        bark_notify.sync_badge(unread)
    if entering_kb:
        background_tasks.add_task(kb_webhook.trigger_kb_sync, data, vault_name)
    return MessageOut(**data)


@app.delete("/api/inbox/{message_id}", status_code=204, tags=["inbox"])
def delete_message(message_id: int, _: None = Depends(require_user_token)) -> None:
    """删除消息（同一事务内一并删除该消息的分享短码，避免脏数据）"""
    with db.get_conn() as conn:
        exists = conn.execute(
            "SELECT 1 FROM messages WHERE id = ?", (message_id,)
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Message not found")
        conn.execute("DELETE FROM share_tokens WHERE message_id = ?", (message_id,))
        conn.execute("DELETE FROM messages WHERE id = ?", (message_id,))
        # 删除可能带走一条未读：同一事务内重算未读数
        unread = _count_unread(conn)
    # 删除成功后同步角标（值未变则由 bark_notify 内部去重，不重复推）
    bark_notify.sync_badge(unread)


@app.post("/api/inbox/{message_id}/kb-sync", response_model=MessageOut, tags=["inbox"])
def resync_knowledge(
    message_id: int,
    background_tasks: BackgroundTasks,
    _: None = Depends(require_user_token),
) -> MessageOut:
    """重新触发知识库同步（仅对已在知识库里的消息有效）

    只重置同步状态并再次推送 Webhook，**不刷新 archived_at**。
    """
    with db.get_conn() as conn:
        data = get_message_or_404(conn, message_id)
        if not data["is_knowledge"]:
            raise HTTPException(status_code=400, detail="Message is not in knowledge base")
        vault_name = db.get_obsidian_vault_name(conn)
        conn.execute(
            "UPDATE messages SET kb_sync_status = 'pending', kb_vault = ?, kb_sync_error = NULL, "
            "updated_at = ? WHERE id = ?",
            (vault_name, utcnow(), message_id),
        )
        data = get_message_or_404(conn, message_id)
    background_tasks.add_task(kb_webhook.trigger_kb_sync, data, vault_name)
    return MessageOut(**data)


@app.patch("/api/agent/inbox/{message_id}/kb-sync", response_model=MessageOut, tags=["agent"])
def kb_sync_callback(
    message_id: int,
    payload: KbSyncCallback,
    _: None = Depends(require_agent_key),
) -> MessageOut:
    """知识库同步服务回调：写回同步状态与结果文件路径（需 X-API-Key）

    只更新知识库相关字段与 updated_at，**不刷新 archived_at**。
    """
    with db.get_conn() as conn:
        get_message_or_404(conn, message_id)

        fields: dict[str, Any] = {"kb_sync_status": payload.kb_sync_status}
        if payload.kb_vault is not None:
            fields["kb_vault"] = payload.kb_vault
        if payload.kb_file_path is not None:
            fields["kb_file_path"] = payload.kb_file_path
        if payload.kb_synced_at is not None:
            fields["kb_synced_at"] = payload.kb_synced_at
        if payload.kb_sync_error is not None:
            fields["kb_sync_error"] = payload.kb_sync_error
        elif payload.kb_sync_status == "synced":
            # 同步成功时显式清掉上一次的错误信息
            fields["kb_sync_error"] = None

        fields["updated_at"] = utcnow()
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        conn.execute(
            f"UPDATE messages SET {set_clause} WHERE id = ?", [*fields.values(), message_id]
        )
        data = get_message_or_404(conn, message_id)
    logger.info(
        "知识库同步回调：message_id=%s status=%s", message_id, payload.kb_sync_status
    )
    return MessageOut(**data)


@app.post("/api/inbox/{message_id}/tags", response_model=MessageOut, tags=["inbox"])
def add_tag(message_id: int, op: TagOp, _: None = Depends(require_user_token)) -> MessageOut:
    """添加标签"""
    with db.get_conn() as conn:
        data = get_message_or_404(conn, message_id)
        tags = data["tags"]
        if op.tag not in tags:
            tags.append(op.tag)
            conn.execute(
                "UPDATE messages SET tags = ?, updated_at = ? WHERE id = ?",
                (json.dumps(tags, ensure_ascii=False), utcnow(), message_id),
            )
            data = get_message_or_404(conn, message_id)
    return MessageOut(**data)


@app.delete("/api/inbox/{message_id}/tags/{tag}", response_model=MessageOut, tags=["inbox"])
def remove_tag(message_id: int, tag: str, _: None = Depends(require_user_token)) -> MessageOut:
    """移除标签"""
    with db.get_conn() as conn:
        data = get_message_or_404(conn, message_id)
        tags = [t for t in data["tags"] if t != tag]
        conn.execute(
            "UPDATE messages SET tags = ?, updated_at = ? WHERE id = ?",
            (json.dumps(tags, ensure_ascii=False), utcnow(), message_id),
        )
        data = get_message_or_404(conn, message_id)
    return MessageOut(**data)


# ---------------------------------------------------------------------------
# 标签与统计
# ---------------------------------------------------------------------------

@app.get("/api/tags", tags=["inbox"])
def list_tags(_: None = Depends(require_user_token)) -> list[dict]:
    """所有标签及数量统计"""
    with db.get_conn() as conn:
        rows = conn.execute("SELECT tags FROM messages").fetchall()
    counts: dict[str, int] = {}
    for row in rows:
        try:
            tags = json.loads(row["tags"] or "[]")
        except (ValueError, TypeError):
            continue
        for tag in tags:
            counts[tag] = counts.get(tag, 0) + 1
    return [{"name": k, "count": v} for k, v in sorted(counts.items(), key=lambda x: -x[1])]


@app.get("/api/stats", response_model=StatsOut, tags=["inbox"])
def stats(_: None = Depends(require_user_token)) -> StatsOut:
    """统计概览：总数、未读、收藏、知识库、来源分布、热门标签"""
    with db.get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        unread = _count_unread(conn)
        starred = conn.execute("SELECT COUNT(*) FROM messages WHERE is_starred = 1").fetchone()[0]
        knowledge = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE is_knowledge = 1"
        ).fetchone()[0]
        source_rows = conn.execute(
            "SELECT source, COUNT(*) AS c FROM messages GROUP BY source ORDER BY c DESC"
        ).fetchall()
        tag_rows = conn.execute("SELECT tags FROM messages").fetchall()

    sources = {r["source"]: r["c"] for r in source_rows}
    tag_counts: dict[str, int] = {}
    for row in tag_rows:
        try:
            tags = json.loads(row["tags"] or "[]")
        except (ValueError, TypeError):
            continue
        for tag in tags:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
    top_tags = [{"name": k, "count": v} for k, v in sorted(tag_counts.items(), key=lambda x: -x[1])[:20]]

    return StatsOut(
        total=total,
        unread=unread,
        starred=starred,
        knowledge=knowledge,
        sources=sources,
        top_tags=top_tags,
    )


# ---------------------------------------------------------------------------
# 服务端设置（持久化在数据库，换设备 / 重装小程序保持一致）
# ---------------------------------------------------------------------------

@app.get("/api/settings", response_model=SettingsOut, tags=["settings"])
def get_settings(_: None = Depends(require_user_token)) -> SettingsOut:
    """读取设置；auto_delete_archived 缺省为 false，obsidian_vault_name 缺省为服务端默认值"""
    with db.get_conn() as conn:
        enabled = cleanup.is_enabled(conn)
        vault_name = db.get_obsidian_vault_name(conn)
    return SettingsOut(
        auto_delete_archived=enabled,
        archive_retention_days=settings.ARCHIVE_RETENTION_DAYS,
        obsidian_vault_name=vault_name,
    )


@app.patch("/api/settings", response_model=SettingsOut, tags=["settings"])
def patch_settings(
    payload: SettingsUpdate, _: None = Depends(require_user_token)
) -> SettingsOut:
    """更新设置；未传的字段保持不变。返回更新后的完整设置"""
    with db.get_conn() as conn:
        if payload.auto_delete_archived is not None:
            cleanup.set_enabled(conn, payload.auto_delete_archived)
            logger.info("设置变更：auto_delete_archived=%s", payload.auto_delete_archived)
        if payload.obsidian_vault_name is not None:
            try:
                saved = db.set_obsidian_vault_name(conn, payload.obsidian_vault_name)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            logger.info("设置变更：obsidian_vault_name=%s", saved)
        enabled = cleanup.is_enabled(conn)
        vault_name = db.get_obsidian_vault_name(conn)
    return SettingsOut(
        auto_delete_archived=enabled,
        archive_retention_days=settings.ARCHIVE_RETENTION_DAYS,
        obsidian_vault_name=vault_name,
    )


# ---------------------------------------------------------------------------
# 单条消息分享：凭短码只读，接收方无需 ACCESS_PASSWORD
# ---------------------------------------------------------------------------

def _shared_message_or_404(conn, code: str) -> dict:
    row = conn.execute(
        "SELECT * FROM share_tokens WHERE code = ?", (code,)
    ).fetchone()
    if not row or row["revoked"]:
        raise HTTPException(status_code=404, detail="Share link not found or revoked")
    if str(row["expires_at"]) < utcnow():
        raise HTTPException(status_code=410, detail="Share link expired")
    msg = conn.execute(
        "SELECT * FROM messages WHERE id = ?", (row["message_id"],)
    ).fetchone()
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    return db.row_to_dict(msg)


@app.post("/api/share", response_model=ShareOut, status_code=status.HTTP_201_CREATED, tags=["share"])
def create_share(body: ShareCreate, _: None = Depends(require_user_token)) -> ShareOut:
    """为一条消息生成随机短码（默认 7 天有效，可撤销）。"""
    with db.get_conn() as conn:
        exists = conn.execute(
            "SELECT 1 FROM messages WHERE id = ?", (body.message_id,)
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Message not found")
        now = datetime.now(timezone.utc)
        expires = now + timedelta(days=settings.SHARE_TTL_DAYS)
        code = ""
        for _ in range(5):
            candidate = secrets.token_urlsafe(18)
            if not conn.execute(
                "SELECT 1 FROM share_tokens WHERE code = ?", (candidate,)
            ).fetchone():
                code = candidate
                break
        if not code:
            raise HTTPException(status_code=500, detail="Failed to generate share code")
        conn.execute(
            "INSERT INTO share_tokens (code, message_id, created_at, expires_at, revoked) "
            "VALUES (?, ?, ?, ?, 0)",
            (code, body.message_id, now.isoformat(timespec="seconds"),
             expires.isoformat(timespec="seconds")),
        )
    return ShareOut(
        code=code,
        path="/pages/share/share?s=" + code,
        expires_at=expires.isoformat(timespec="seconds"),
        ttl_days=settings.SHARE_TTL_DAYS,
    )


@app.get("/api/share/{code}", response_model=SharedMessageOut, tags=["share"])
def read_share(code: str) -> SharedMessageOut:
    """短码即凭证：不校验 token，只返回这一条消息的公开字段。"""
    if len(code) > 64 or not re.fullmatch(r"[A-Za-z0-9_-]+", code):
        raise HTTPException(status_code=404, detail="Share link not found")
    with db.get_conn() as conn:
        data = _shared_message_or_404(conn, code)
    return SharedMessageOut(
        title=data["title"],
        content=data["content"],
        source=data["source"],
        url=data["url"],
        tags=data["tags"],
        created_at=data["created_at"],
    )


@app.delete("/api/share/{code}", status_code=204, tags=["share"])
def revoke_share(code: str, _: None = Depends(require_user_token)) -> None:
    """撤销分享（保留记录便于审计，不物理删除）。"""
    with db.get_conn() as conn:
        cur = conn.execute(
            "UPDATE share_tokens SET revoked = 1 WHERE code = ?", (code,)
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Share link not found")
