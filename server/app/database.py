"""数据库层：SQLite 连接管理、表结构与非破坏性迁移"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from .config import settings
from .logs import get_logger

DB_PATH = settings.DB_PATH
logger = get_logger("db")

# 「已归档」口径与小程序四分类一致：已读、未标星、未入知识库
# （收藏与知识库优先，一条消息只属于一个分类）
ARCHIVED_SQL = "is_read = 1 AND is_starred = 0 AND is_knowledge = 0"

# --- 迁移用 SQL（幂等，可重复执行）-----------------------------------------
ADD_ARCHIVED_AT_SQL = "ALTER TABLE messages ADD COLUMN archived_at TEXT"
# 历史回填：只给「当前处于归档视图」的消息写 archived_at = created_at，
# 未归档的保持 NULL（NULL 永不满足删除条件）。
BACKFILL_ARCHIVED_AT_SQL = (
    f"UPDATE messages SET archived_at = created_at WHERE {ARCHIVED_SQL} AND archived_at IS NULL"
)
INDEX_ARCHIVED_AT_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_messages_archived_at ON messages(archived_at)"
)
INDEX_KNOWLEDGE_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_messages_knowledge ON messages(is_knowledge)"
)

# 1.2.0 新增的知识库相关列：{列名: ADD COLUMN 用的列定义}。
# 逐列检测、逐列补齐，绝不依赖 archived_at 是否存在（旧库早已有该列）。
KB_COLUMN_DDL: dict[str, str] = {
    "is_knowledge": "is_knowledge INTEGER NOT NULL DEFAULT 0",
    "kb_sync_status": "kb_sync_status TEXT",
    "kb_vault": "kb_vault TEXT",
    "kb_file_path": "kb_file_path TEXT",
    "kb_synced_at": "kb_synced_at TEXT",
    "kb_sync_error": "kb_sync_error TEXT",
}

# Obsidian Vault 名称在 settings 表里的键名
OBSIDIAN_VAULT_SETTING_KEY = "obsidian_vault_name"

# Vault 名称里不允许出现的字符（路径分隔符与 Windows 保留字符）
_INVALID_VAULT_CHARS = frozenset('/\\:*?"<>|')
_VAULT_NAME_ERROR = (
    "Obsidian Vault 名称不合法：不能包含路径分隔符或特殊字符，且长度需在 1-64 之间"
)


def utcnow() -> str:
    """当前 UTC 时间（ISO8601，秒精度），全项目统一格式"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db() -> dict:
    """初始化数据库表与索引（幂等），随后执行非破坏性迁移。

    返回迁移结果 {"added_column": bool, "backfilled": int}
    """
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                title       TEXT    NOT NULL DEFAULT '',
                content     TEXT    NOT NULL DEFAULT '',
                source      TEXT    NOT NULL DEFAULT '',
                url         TEXT    NOT NULL DEFAULT '',
                tags        TEXT    NOT NULL DEFAULT '[]',
                extra       TEXT    NOT NULL DEFAULT '{}',
                is_read     INTEGER NOT NULL DEFAULT 0,
                is_starred  INTEGER NOT NULL DEFAULT 0,
                archived_at TEXT,
                is_knowledge INTEGER NOT NULL DEFAULT 0,
                kb_sync_status TEXT,
                kb_vault      TEXT,
                kb_file_path  TEXT,
                kb_synced_at  TEXT,
                kb_sync_error TEXT,
                created_at  TEXT    NOT NULL,
                updated_at  TEXT    NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_messages_source ON messages(source);
            CREATE INDEX IF NOT EXISTS idx_messages_created_at ON messages(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_messages_read ON messages(is_read);
            CREATE INDEX IF NOT EXISTS idx_messages_starred ON messages(is_starred);
            -- 注意：idx_messages_knowledge 不能放在这里。
            -- 旧库走 CREATE TABLE IF NOT EXISTS 时是空操作，is_knowledge 列还不存在，
            -- 建索引会直接报 "no such column: is_knowledge"。该索引统一在 migrate_db()
            -- 补齐列之后创建（见 INDEX_KNOWLEDGE_SQL）。

            CREATE TABLE IF NOT EXISTS share_tokens (
                code        TEXT PRIMARY KEY,
                message_id  INTEGER NOT NULL,
                created_at  TEXT NOT NULL,
                expires_at  TEXT NOT NULL,
                revoked     INTEGER NOT NULL DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_share_expires ON share_tokens(expires_at);
            CREATE INDEX IF NOT EXISTS idx_share_message ON share_tokens(message_id);

            -- 服务端设置：换设备 / 重装小程序后状态一致
            CREATE TABLE IF NOT EXISTS settings (
                key        TEXT PRIMARY KEY,
                value      TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
    return migrate_db()


def migrate_db() -> dict:
    """非破坏性迁移：逐列检测并补齐 1.2.0 需要的列（幂等）。

    只做 ADD COLUMN + 一次历史回填，不删列、不改类型、不动其它数据。
    关键点：**逐列检测**，不能用「archived_at 是否存在」当总开关 ——
    线上旧库早已有 archived_at，若把新列迁移挂在那个判断下就永远补不上。

    返回 {"added_column": bool, "backfilled": int, "added_columns": list[str]} 供日志与验证使用。
    """
    result: dict = {"added_column": False, "backfilled": 0, "added_columns": []}
    with get_conn() as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(messages)")}

        # 先补知识库相关列：回填 SQL 里的 ARCHIVED_SQL 引用了 is_knowledge，
        # 必须保证列已存在再执行回填。
        for name, ddl in KB_COLUMN_DDL.items():
            if name in columns:
                continue
            conn.execute(f"ALTER TABLE messages ADD COLUMN {ddl}")
            columns.add(name)
            result["added_columns"].append(name)
            logger.info("迁移：ALTER TABLE messages ADD COLUMN %s", ddl)

        if "archived_at" not in columns:
            conn.execute(ADD_ARCHIVED_AT_SQL)
            result["added_column"] = True
            logger.info("迁移：%s", ADD_ARCHIVED_AT_SQL)
            cur = conn.execute(BACKFILL_ARCHIVED_AT_SQL)
            result["backfilled"] = cur.rowcount
            logger.info("迁移回填：%s -> 影响 %d 行", BACKFILL_ARCHIVED_AT_SQL, cur.rowcount)
        else:
            logger.info("迁移：archived_at 列已存在，跳过新增与回填")

        conn.execute(INDEX_ARCHIVED_AT_SQL)
        conn.execute(INDEX_KNOWLEDGE_SQL)
        logger.info(
            "迁移完成：新增列 %s，历史数据保持 is_knowledge=0（未改动任何历史行）",
            result["added_columns"] or "无",
        )
    return result


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    """获取数据库连接的上下文管理器，自动提交/回滚/关闭"""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    """读取设置值，不存在返回 default"""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    """写入设置值（存在则覆盖）"""
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, utcnow()),
    )


def validate_vault_name(name: str) -> str:
    """校验并清洗 Obsidian Vault 名称。

    规则：去首尾空白；长度 1-64；不含 / \\ : * ? " < > | 与 ..；
    不含 ASCII 控制字符；不以 . 开头；不以 . 或空格结尾。
    不合法时抛 ValueError（由调用方转成 HTTP 400）。
    """
    cleaned = str(name if name is not None else "").strip()
    invalid = (
        not cleaned
        or len(cleaned) > 64
        or ".." in cleaned
        or any(ch in _INVALID_VAULT_CHARS for ch in cleaned)
        or any(ord(ch) < 32 for ch in cleaned)
        or cleaned.startswith(".")
        or cleaned.endswith(".")
        or cleaned.endswith(" ")
    )
    if invalid:
        raise ValueError(_VAULT_NAME_ERROR)
    return cleaned


def get_obsidian_vault_name(conn: sqlite3.Connection) -> str:
    """读取 Obsidian Vault 名称；未设置或空白时返回服务端默认值"""
    raw = get_setting(conn, OBSIDIAN_VAULT_SETTING_KEY, None)
    cleaned = str(raw or "").strip()
    if not cleaned:
        return settings.DEFAULT_OBSIDIAN_VAULT
    try:
        return validate_vault_name(cleaned)
    except ValueError:
        # 只有直接改库才可能写入非法值；兜底回默认，避免把坏名字发给同步服务
        logger.warning("settings.%s 的值不合法，回退到默认值", OBSIDIAN_VAULT_SETTING_KEY)
        return settings.DEFAULT_OBSIDIAN_VAULT


def set_obsidian_vault_name(conn: sqlite3.Connection, name: str) -> str:
    """校验并持久化 Obsidian Vault 名称，返回清洗后的名称"""
    cleaned = validate_vault_name(name)
    set_setting(conn, OBSIDIAN_VAULT_SETTING_KEY, cleaned)
    return cleaned


def row_to_dict(row: sqlite3.Row) -> dict:
    """将 sqlite3.Row 转为可序列化 dict，解析 JSON 字段"""
    data = dict(row)
    try:
        data["tags"] = json.loads(data.get("tags") or "[]")
    except (ValueError, TypeError):
        data["tags"] = []
    try:
        data["extra"] = json.loads(data.get("extra") or "{}")
    except (ValueError, TypeError):
        data["extra"] = {}
    data["is_read"] = bool(data["is_read"])
    data["is_starred"] = bool(data["is_starred"])
    data["is_knowledge"] = bool(data.get("is_knowledge", 0))
    # 旧库迁移前可能没有这些列，统一兜底为 None
    data.setdefault("archived_at", None)
    for key in ("kb_sync_status", "kb_vault", "kb_file_path", "kb_synced_at", "kb_sync_error"):
        data.setdefault(key, None)
    return data
