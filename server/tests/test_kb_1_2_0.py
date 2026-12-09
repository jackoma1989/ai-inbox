"""1.2.0 离线测试：知识库四分类 / Obsidian Vault 设置 / 迁移 / Webhook。

全部用临时 SQLite（tmp_path），不触碰任何真实数据库，也不发任何真实网络请求
（kb_webhook 的 urlopen 一律被 monkeypatch 替换）。
"""
import json
import os
import sqlite3
import sys
import tempfile
import urllib.error
from pathlib import Path

import pytest

# 必须在导入 app.config 之前指定 DB_PATH，避免在 server/ 下生成 data/ 目录
_BOOTSTRAP_DIR = tempfile.mkdtemp(prefix="ai_inbox_test_")
os.environ["DB_PATH"] = os.path.join(_BOOTSTRAP_DIR, "bootstrap.db")

SERVER_DIR = Path(__file__).resolve().parent.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app import cleanup  # noqa: E402
from app import database as db  # noqa: E402
from app import kb_webhook  # noqa: E402
from app import main as main_module  # noqa: E402
from app.auth import _make_token  # noqa: E402
from app.config import settings  # noqa: E402
from app.schemas import MessageCreate  # noqa: E402

OLD_TS = "2020-01-01T00:00:00+00:00"


def user_headers() -> dict:
    return {"Authorization": "Bearer " + _make_token(settings.ACCESS_PASSWORD)}


def agent_headers() -> dict:
    return {"X-API-Key": sorted(settings.AGENT_API_KEYS)[0]}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """每个用例一个全新的临时库 + 被 mock 掉的知识库同步触发器"""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "inbox.db"))
    db.init_db()
    calls: list = []
    monkeypatch.setattr(
        kb_webhook, "trigger_kb_sync", lambda data, vault: calls.append((data, vault))
    )
    c = TestClient(main_module.app)
    c.kb_calls = calls
    return c


def push(client, **kw) -> int:
    body = {"title": "t", "content": "c", "source": "unit-test"}
    body.update(kw)
    r = client.post("/api/inbox", json=body, headers=agent_headers())
    assert r.status_code == 201, r.text
    return r.json()["id"]


def count(client, **params) -> int:
    r = client.get(
        "/api/inbox", params={"page": 1, "page_size": 1, **params}, headers=user_headers()
    )
    assert r.status_code == 200, r.text
    return r.json()["total"]


# ---------------------------------------------------------------------------
# 1. 四分类过滤与互斥
# ---------------------------------------------------------------------------

def test_app_version_is_1_2_0():
    assert main_module.app.version == "1.2.0"


def test_four_categories_are_mutually_exclusive_and_exhaustive(client):
    unread = push(client, title="unread")
    archive = push(client, title="archive", is_read=True)
    starred = push(client, title="starred", is_starred=True)
    knowledge = push(client, title="knowledge", is_knowledge=True)

    assert count(client, is_read=False, is_starred=False, is_knowledge=False) == 1
    assert count(client, is_read=True, is_starred=False, is_knowledge=False) == 1
    assert count(client, is_starred=True, is_knowledge=False) == 1
    assert count(client, is_knowledge=True, is_starred=False) == 1
    # 四类之和 == 全部，且没有任何一条被重复计数
    assert count(client) == 4
    assert count(client, is_knowledge=False) == 3

    def ids(**params):
        r = client.get(
            "/api/inbox", params={"page": 1, "page_size": 50, **params}, headers=user_headers()
        )
        return sorted(i["id"] for i in r.json()["items"])

    assert ids(is_read=False, is_starred=False, is_knowledge=False) == [unread]
    assert ids(is_read=True, is_starred=False, is_knowledge=False) == [archive]
    assert ids(is_starred=True, is_knowledge=False) == [starred]
    assert ids(is_knowledge=True, is_starred=False) == [knowledge]


def test_push_rejects_starred_and_knowledge_together(client):
    r = client.post(
        "/api/inbox",
        json={"title": "x", "is_starred": True, "is_knowledge": True},
        headers=agent_headers(),
    )
    assert r.status_code == 400
    assert "mutually exclusive" in r.json()["detail"]
    assert count(client) == 0


def test_push_batch_rejects_starred_and_knowledge_together(client):
    r = client.post(
        "/api/inbox/batch",
        json={"messages": [{"title": "x", "is_starred": True, "is_knowledge": True}]},
        headers=agent_headers(),
    )
    assert r.status_code == 400
    assert count(client) == 0


def test_patch_rejects_starred_and_knowledge_together(client):
    mid = push(client)
    r = client.patch(
        f"/api/inbox/{mid}",
        json={"is_starred": True, "is_knowledge": True},
        headers=user_headers(),
    )
    assert r.status_code == 400
    assert "mutually exclusive" in r.json()["detail"]


def test_patch_knowledge_clears_starred(client):
    mid = push(client, is_starred=True)
    r = client.patch(f"/api/inbox/{mid}", json={"is_knowledge": True}, headers=user_headers())
    assert r.status_code == 200
    body = r.json()
    assert body["is_knowledge"] is True
    assert body["is_starred"] is False
    assert body["kb_sync_status"] == "pending"
    assert body["kb_vault"] == settings.DEFAULT_OBSIDIAN_VAULT
    # 新移入知识库 -> 后台任务被触发一次
    assert len(client.kb_calls) == 1
    assert client.kb_calls[0][1] == settings.DEFAULT_OBSIDIAN_VAULT


def test_patch_starred_clears_knowledge(client):
    mid = push(client, is_knowledge=True)
    assert len(client.kb_calls) == 1
    r = client.patch(f"/api/inbox/{mid}", json={"is_starred": True}, headers=user_headers())
    assert r.status_code == 200
    body = r.json()
    assert body["is_starred"] is True
    assert body["is_knowledge"] is False
    # 标星不触发同步
    assert len(client.kb_calls) == 1


def test_push_knowledge_triggers_sync_once(client):
    mid = push(client, is_knowledge=True)
    r = client.get(f"/api/inbox/{mid}", headers=user_headers())
    body = r.json()
    assert body["is_knowledge"] is True
    assert body["kb_sync_status"] == "pending"
    assert body["kb_vault"] == settings.DEFAULT_OBSIDIAN_VAULT
    assert body["kb_sync_error"] is None
    assert body["archived_at"] is None
    assert len(client.kb_calls) == 1


def test_push_batch_knowledge_triggers_sync_per_message(client):
    r = client.post(
        "/api/inbox/batch",
        json={
            "messages": [
                {"title": "a", "is_knowledge": True},
                {"title": "b"},
                {"title": "c", "is_knowledge": True},
            ]
        },
        headers=agent_headers(),
    )
    assert r.status_code == 201
    assert r.json()["count"] == 3
    assert len(client.kb_calls) == 2


def test_stats_reports_knowledge(client):
    push(client)
    push(client, is_knowledge=True)
    push(client, is_starred=True)
    body = client.get("/api/stats", headers=user_headers()).json()
    assert body["knowledge"] == 1
    assert body["starred"] == 1
    assert body["total"] == 3


def test_openapi_exposes_new_fields(client):
    spec = client.get("/openapi.json").json()
    assert spec["info"]["version"] == "1.2.0"
    props = spec["components"]["schemas"]["MessageOut"]["properties"]
    for key in (
        "is_knowledge",
        "kb_sync_status",
        "kb_vault",
        "kb_file_path",
        "kb_synced_at",
        "kb_sync_error",
    ):
        assert key in props, key
    assert "obsidian_vault_name" in spec["components"]["schemas"]["SettingsOut"]["properties"]
    assert "knowledge" in spec["components"]["schemas"]["StatsOut"]["properties"]


# ---------------------------------------------------------------------------
# 2. archived_at 状态机 + 自动清理绝不删知识库
# ---------------------------------------------------------------------------

def test_archived_at_state_machine_with_knowledge(client):
    mid = push(client)  # 未读
    r = client.patch(f"/api/inbox/{mid}", json={"is_read": True}, headers=user_headers())
    assert r.json()["archived_at"] is not None  # 未读 -> 归档

    r = client.patch(f"/api/inbox/{mid}", json={"is_knowledge": True}, headers=user_headers())
    assert r.json()["archived_at"] is None  # 入知识库 -> 离开归档

    r = client.patch(f"/api/inbox/{mid}", json={"is_knowledge": False}, headers=user_headers())
    assert r.json()["archived_at"] is not None  # 出知识库（已读未标星）-> 重新计时


def test_leaving_knowledge_keeps_file_path_and_synced_at(client):
    mid = push(client, is_knowledge=True)
    r = client.patch(
        f"/api/agent/inbox/{mid}/kb-sync",
        json={
            "kb_sync_status": "synced",
            "kb_vault": "知识库",
            "kb_file_path": "知识库/AI与工程/示例.md",
            "kb_synced_at": "2026-12-07T00:00:00+00:00",
        },
        headers=agent_headers(),
    )
    assert r.status_code == 200

    r = client.patch(f"/api/inbox/{mid}", json={"is_knowledge": False}, headers=user_headers())
    body = r.json()
    assert body["is_knowledge"] is False
    # 只改库内标记：Obsidian 侧文件不动，已同步信息不清空
    assert body["kb_file_path"] == "知识库/AI与工程/示例.md"
    assert body["kb_synced_at"] == "2026-12-07T00:00:00+00:00"


def test_cleanup_never_deletes_knowledge(client):
    archived = push(client, title="archived", is_read=True, created_at=OLD_TS)
    starred = push(client, title="starred", is_read=True, is_starred=True, created_at=OLD_TS)
    unread = push(client, title="unread", created_at=OLD_TS)
    knowledge = push(client, title="kb", is_read=True, is_knowledge=True, created_at=OLD_TS)

    # 故意把知识库那条的 archived_at 也写成很早的时间：
    # 只剩 is_knowledge = 0 这一个条件能保护它，证明守卫真的生效。
    with db.get_conn() as conn:
        conn.execute("UPDATE messages SET archived_at = ? WHERE id = ?", (OLD_TS, knowledge))
        conn.execute("UPDATE messages SET archived_at = ? WHERE id = ?", (OLD_TS, starred))

    r = client.patch("/api/settings", json={"auto_delete_archived": True}, headers=user_headers())
    assert r.status_code == 200
    assert r.json()["auto_delete_archived"] is True

    result = cleanup.run_cleanup()
    assert result["enabled"] is True
    assert result["deleted"] == 1
    assert result["ids"] == [archived]

    remaining = client.get(
        "/api/inbox", params={"page": 1, "page_size": 50}, headers=user_headers()
    ).json()
    ids = sorted(i["id"] for i in remaining["items"])
    assert ids == sorted([starred, unread, knowledge])


def test_cleanup_disabled_deletes_nothing(client):
    push(client, title="archived", is_read=True, created_at=OLD_TS)
    result = cleanup.run_cleanup()
    assert result["enabled"] is False
    assert result["deleted"] == 0
    assert count(client) == 1


# ---------------------------------------------------------------------------
# 3. 旧库幂等迁移
# ---------------------------------------------------------------------------

LEGACY_COLUMNS = """
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL DEFAULT '',
    content     TEXT    NOT NULL DEFAULT '',
    source      TEXT    NOT NULL DEFAULT '',
    url         TEXT    NOT NULL DEFAULT '',
    tags        TEXT    NOT NULL DEFAULT '[]',
    extra       TEXT    NOT NULL DEFAULT '{}',
    is_read     INTEGER NOT NULL DEFAULT 0,
    is_starred  INTEGER NOT NULL DEFAULT 0,
"""

LEGACY_SETTINGS = """
CREATE TABLE settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _make_legacy_db(path: Path, with_archived_at: bool) -> None:
    """手工造一个「1.1.0 之前」的库：没有 is_knowledge / kb_* 列。

    注意这里不能用 str.format —— SQL 里的 '{}' / '[]' 字面量会被当成占位符。
    """
    archived_col = "    archived_at TEXT,\n" if with_archived_at else ""
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE messages (\n"
        + LEGACY_COLUMNS
        + archived_col
        + "    created_at  TEXT    NOT NULL,\n"
        + "    updated_at  TEXT    NOT NULL\n"
        + ");\n"
        + LEGACY_SETTINGS
    )
    if with_archived_at:
        conn.executemany(
            "INSERT INTO messages (title, is_read, is_starred, archived_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("old-archived", 1, 0, OLD_TS, "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
                ("old-unread", 0, 0, None, "2026-01-02T00:00:00+00:00", "2026-01-02T00:00:00+00:00"),
                ("old-starred", 1, 1, None, "2026-01-03T00:00:00+00:00", "2026-01-03T00:00:00+00:00"),
            ],
        )
    else:
        conn.executemany(
            "INSERT INTO messages (title, is_read, is_starred, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                ("old-archived", 1, 0, "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
                ("old-unread", 0, 0, "2026-01-02T00:00:00+00:00", "2026-01-02T00:00:00+00:00"),
                ("old-starred", 1, 1, "2026-01-03T00:00:00+00:00", "2026-01-03T00:00:00+00:00"),
            ],
        )
    conn.commit()
    conn.close()


def test_migrate_legacy_db_that_already_has_archived_at(tmp_path, monkeypatch):
    """关键回归：旧库已有 archived_at，新列必须仍然被补齐（逐列检测）"""
    legacy = tmp_path / "legacy.db"
    _make_legacy_db(legacy, with_archived_at=True)
    monkeypatch.setattr(db, "DB_PATH", str(legacy))

    result = db.migrate_db()
    assert result["added_column"] is False  # archived_at 早已存在
    assert result["backfilled"] == 0
    assert set(result["added_columns"]) == set(db.KB_COLUMN_DDL)

    conn = sqlite3.connect(legacy)
    conn.row_factory = sqlite3.Row
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
    assert set(db.KB_COLUMN_DDL) <= columns
    # 历史行全部保持 is_knowledge = 0，archived_at 一律未被改动
    rows = conn.execute("SELECT * FROM messages ORDER BY id").fetchall()
    assert [r["is_knowledge"] for r in rows] == [0, 0, 0]
    assert rows[0]["archived_at"] == OLD_TS
    assert rows[1]["archived_at"] is None
    assert rows[2]["archived_at"] is None
    assert all(r["kb_sync_status"] is None for r in rows)
    conn.close()

    # 幂等：再跑一次什么都不新增
    again = db.migrate_db()
    assert again["added_columns"] == []
    assert again["added_column"] is False
    assert again["backfilled"] == 0


def test_migrate_very_old_db_backfills_archived_at(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy2.db"
    _make_legacy_db(legacy, with_archived_at=False)
    monkeypatch.setattr(db, "DB_PATH", str(legacy))

    result = db.migrate_db()
    assert result["added_column"] is True
    assert result["backfilled"] == 1  # 只有「已读且未标星」那一条
    assert set(result["added_columns"]) == set(db.KB_COLUMN_DDL)

    conn = sqlite3.connect(legacy)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM messages ORDER BY id").fetchall()
    assert [r["is_knowledge"] for r in rows] == [0, 0, 0]
    assert rows[0]["archived_at"] == "2026-01-01T00:00:00+00:00"
    assert rows[1]["archived_at"] is None
    assert rows[2]["archived_at"] is None
    conn.close()


def test_indexes_created_on_migration(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy3.db"
    _make_legacy_db(legacy, with_archived_at=True)
    monkeypatch.setattr(db, "DB_PATH", str(legacy))
    db.migrate_db()

    conn = sqlite3.connect(legacy)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    conn.close()
    assert "idx_messages_archived_at" in names
    assert "idx_messages_knowledge" in names


def test_init_db_on_legacy_db_does_not_crash(tmp_path, monkeypatch):
    """回归：服务启动走的是 init_db()（CREATE TABLE IF NOT EXISTS + migrate_db）。

    旧库上 CREATE TABLE IF NOT EXISTS 是空操作，此时 is_knowledge 列还不存在，
    若把 idx_messages_knowledge 建在 executescript 里会直接报
    "no such column: is_knowledge" 导致容器启动失败。
    """
    legacy = tmp_path / "legacy_startup.db"
    _make_legacy_db(legacy, with_archived_at=True)
    monkeypatch.setattr(db, "DB_PATH", str(legacy))

    result = db.init_db()  # 不能抛异常
    assert set(result["added_columns"]) == set(db.KB_COLUMN_DDL)

    conn = sqlite3.connect(legacy)
    conn.row_factory = sqlite3.Row
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
    assert set(db.KB_COLUMN_DDL) <= columns
    rows = conn.execute("SELECT * FROM messages ORDER BY id").fetchall()
    assert [r["is_knowledge"] for r in rows] == [0, 0, 0]
    assert rows[0]["archived_at"] == OLD_TS
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    conn.close()
    assert "idx_messages_knowledge" in names
    assert "idx_messages_archived_at" in names

    # 再启动一次仍然幂等
    again = db.init_db()
    assert again["added_columns"] == []


def test_init_db_on_very_old_db_does_not_crash(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy_startup2.db"
    _make_legacy_db(legacy, with_archived_at=False)
    monkeypatch.setattr(db, "DB_PATH", str(legacy))

    result = db.init_db()
    assert result["added_column"] is True
    assert result["backfilled"] == 1
    assert set(result["added_columns"]) == set(db.KB_COLUMN_DDL)

    conn = sqlite3.connect(legacy)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM messages ORDER BY id").fetchall()
    assert [r["is_knowledge"] for r in rows] == [0, 0, 0]
    assert rows[0]["archived_at"] == "2026-01-01T00:00:00+00:00"
    conn.close()


def test_init_db_on_fresh_db_creates_knowledge_index(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "fresh.db"))
    db.init_db()
    conn = sqlite3.connect(tmp_path / "fresh.db")
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    conn.close()
    assert "idx_messages_knowledge" in names


# ---------------------------------------------------------------------------
# 4. Obsidian Vault 设置
# ---------------------------------------------------------------------------

def test_validate_vault_name_accepts_and_cleans():
    assert db.validate_vault_name("  知识库  ") == "知识库"
    assert db.validate_vault_name("My Vault") == "My Vault"
    assert db.validate_vault_name("a" * 64) == "a" * 64


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "../evil",
        "a/b",
        "a\\b",
        "a..b",
        ".hidden",
        "name.",
        "bad:name",
        "bad*name",
        "bad?name",
        'bad"name',
        "bad<name",
        "bad>name",
        "bad|name",
        "ctl\x01name",
        "x" * 65,
    ],
)
def test_validate_vault_name_rejects(bad):
    with pytest.raises(ValueError) as exc:
        db.validate_vault_name(bad)
    assert "Obsidian Vault 名称不合法" in str(exc.value)


def test_settings_vault_default_and_roundtrip(client):
    body = client.get("/api/settings", headers=user_headers()).json()
    assert body["obsidian_vault_name"] == settings.DEFAULT_OBSIDIAN_VAULT

    r = client.patch(
        "/api/settings", json={"obsidian_vault_name": "  我的知识库  "}, headers=user_headers()
    )
    assert r.status_code == 200
    assert r.json()["obsidian_vault_name"] == "我的知识库"

    body = client.get("/api/settings", headers=user_headers()).json()
    assert body["obsidian_vault_name"] == "我的知识库"
    # 其它字段不受影响
    assert body["auto_delete_archived"] is False
    assert body["archive_retention_days"] == settings.ARCHIVE_RETENTION_DAYS


@pytest.mark.parametrize("bad", ["../evil", "a/b"])
def test_settings_vault_invalid_returns_400(client, bad):
    r = client.patch("/api/settings", json={"obsidian_vault_name": bad}, headers=user_headers())
    assert r.status_code == 400
    assert "Obsidian Vault 名称不合法" in r.json()["detail"]
    # 非法值没有被写进数据库
    body = client.get("/api/settings", headers=user_headers()).json()
    assert body["obsidian_vault_name"] == settings.DEFAULT_OBSIDIAN_VAULT


def test_settings_patch_other_field_keeps_vault(client):
    client.patch("/api/settings", json={"obsidian_vault_name": "第二库"}, headers=user_headers())
    r = client.patch("/api/settings", json={"auto_delete_archived": True}, headers=user_headers())
    assert r.status_code == 200
    assert r.json()["obsidian_vault_name"] == "第二库"
    assert r.json()["auto_delete_archived"] is True


def test_new_message_uses_configured_vault(client):
    client.patch("/api/settings", json={"obsidian_vault_name": "第二库"}, headers=user_headers())
    mid = push(client, is_knowledge=True)
    body = client.get(f"/api/inbox/{mid}", headers=user_headers()).json()
    assert body["kb_vault"] == "第二库"
    assert client.kb_calls[0][1] == "第二库"


# ---------------------------------------------------------------------------
# 5. kb-sync 两个接口
# ---------------------------------------------------------------------------

def test_kb_sync_rejects_non_knowledge_message(client):
    mid = push(client)
    r = client.post(f"/api/inbox/{mid}/kb-sync", headers=user_headers())
    assert r.status_code == 400
    assert "not in knowledge base" in r.json()["detail"]
    assert len(client.kb_calls) == 0


def test_kb_sync_404_for_missing_message(client):
    r = client.post("/api/inbox/99999/kb-sync", headers=user_headers())
    assert r.status_code == 404


def test_kb_sync_resets_status_and_triggers(client):
    mid = push(client, is_knowledge=True)
    assert len(client.kb_calls) == 1

    client.patch(
        f"/api/agent/inbox/{mid}/kb-sync",
        json={"kb_sync_status": "failed", "kb_sync_error": "上游超时"},
        headers=agent_headers(),
    )
    r = client.post(f"/api/inbox/{mid}/kb-sync", headers=user_headers())
    assert r.status_code == 200
    body = r.json()
    assert body["kb_sync_status"] == "pending"
    assert body["kb_sync_error"] is None
    assert body["kb_vault"] == settings.DEFAULT_OBSIDIAN_VAULT
    assert len(client.kb_calls) == 2


def test_kb_sync_does_not_refresh_archived_at(client):
    mid = push(client, is_knowledge=True)
    with db.get_conn() as conn:
        conn.execute("UPDATE messages SET archived_at = ? WHERE id = ?", (OLD_TS, mid))
    r = client.post(f"/api/inbox/{mid}/kb-sync", headers=user_headers())
    assert r.status_code == 200
    assert r.json()["archived_at"] == OLD_TS


def test_agent_callback_requires_api_key(client):
    mid = push(client, is_knowledge=True)
    r = client.patch(
        f"/api/agent/inbox/{mid}/kb-sync", json={"kb_sync_status": "synced"}
    )
    assert r.status_code == 401
    r = client.patch(
        f"/api/agent/inbox/{mid}/kb-sync",
        json={"kb_sync_status": "synced"},
        headers={"X-API-Key": "definitely-not-a-valid-key"},
    )
    assert r.status_code == 401


def test_agent_callback_writes_back_synced(client):
    mid = push(client, is_knowledge=True)
    r = client.patch(
        f"/api/agent/inbox/{mid}/kb-sync",
        json={
            "kb_sync_status": "synced",
            "kb_vault": "知识库",
            "kb_file_path": "知识库/AI与工程/示例.md",
            "kb_synced_at": "2026-12-07T01:02:03+00:00",
        },
        headers=agent_headers(),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["kb_sync_status"] == "synced"
    assert body["kb_vault"] == "知识库"
    assert body["kb_file_path"] == "知识库/AI与工程/示例.md"
    assert body["kb_synced_at"] == "2026-12-07T01:02:03+00:00"
    assert body["kb_sync_error"] is None


def test_agent_callback_clears_previous_error_on_synced(client):
    mid = push(client, is_knowledge=True)
    client.patch(
        f"/api/agent/inbox/{mid}/kb-sync",
        json={"kb_sync_status": "failed", "kb_sync_error": "第一次失败"},
        headers=agent_headers(),
    )
    r = client.patch(
        f"/api/agent/inbox/{mid}/kb-sync",
        json={"kb_sync_status": "synced"},
        headers=agent_headers(),
    )
    assert r.json()["kb_sync_error"] is None


def test_agent_callback_404_for_missing_message(client):
    r = client.patch(
        "/api/agent/inbox/99999/kb-sync",
        json={"kb_sync_status": "synced"},
        headers=agent_headers(),
    )
    assert r.status_code == 404


def test_agent_callback_does_not_refresh_archived_at(client):
    mid = push(client, is_knowledge=True)
    with db.get_conn() as conn:
        conn.execute("UPDATE messages SET archived_at = ? WHERE id = ?", (OLD_TS, mid))
    r = client.patch(
        f"/api/agent/inbox/{mid}/kb-sync",
        json={"kb_sync_status": "synced"},
        headers=agent_headers(),
    )
    assert r.json()["archived_at"] == OLD_TS


# ---------------------------------------------------------------------------
# 6. kb_webhook 本身（全部 mock urlopen，绝不发真实请求）
# ---------------------------------------------------------------------------

class _FakeResponse:
    def __init__(self, status: int = 200, body: bytes = b"{}"):
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def getcode(self) -> int:
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture()
def kb_row(tmp_path, monkeypatch):
    """建一条已入知识库的消息，返回 (id, data)"""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "kb.db"))
    db.init_db()
    with db.get_conn() as conn:
        mid, vault = main_module.insert_message(
            conn, MessageCreate(title="标题", content="正文", is_knowledge=True)
        )
        data = main_module.get_message_or_404(conn, mid)
    assert vault == settings.DEFAULT_OBSIDIAN_VAULT
    return mid, data


def _row(mid: int) -> sqlite3.Row:
    with db.get_conn() as conn:
        return conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()


def test_webhook_marks_failed_when_not_configured(kb_row, monkeypatch):
    mid, data = kb_row
    monkeypatch.setattr(settings, "KB_SYNC_WEBHOOK_URL", "")
    kb_webhook.trigger_kb_sync(data, "知识库")
    row = _row(mid)
    assert row["kb_sync_status"] == "failed"
    assert row["kb_sync_error"] == "未配置知识库同步服务地址"


def test_webhook_posts_expected_payload_and_keeps_pending(kb_row, monkeypatch):
    mid, data = kb_row
    monkeypatch.setattr(settings, "KB_SYNC_WEBHOOK_URL", "https://sync.example.com/kb-sync")
    monkeypatch.setattr(settings, "KB_SYNC_API_KEY", "unit-test-key")
    captured: dict = {}

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured["timeout"] = timeout
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResponse(200, b'{"status":"accepted"}')

    monkeypatch.setattr(kb_webhook.urllib.request, "urlopen", fake_urlopen)
    kb_webhook.trigger_kb_sync(data, "知识库")

    assert captured["url"] == "https://sync.example.com/kb-sync"
    assert captured["headers"]["content-type"] == "application/json"
    assert captured["headers"]["x-api-key"] == "unit-test-key"
    assert captured["timeout"] == settings.KB_SYNC_TIMEOUT_SEC
    body = captured["body"]
    assert body["message_id"] == mid
    assert body["vault_name"] == "知识库"
    assert body["title"] == "标题"
    assert body["content"] == "正文"
    assert body["source"] == data["source"]
    assert body["tags"] == []
    assert body["extra"] == {}
    assert body["created_at"] == data["created_at"]

    # 2xx 但没有显式完成 -> 保持 pending 等回调
    row = _row(mid)
    assert row["kb_sync_status"] == "pending"


def test_webhook_omits_api_key_header_when_empty(kb_row, monkeypatch):
    _mid, data = kb_row
    monkeypatch.setattr(settings, "KB_SYNC_WEBHOOK_URL", "https://sync.example.com/kb-sync")
    monkeypatch.setattr(settings, "KB_SYNC_API_KEY", "")
    captured: dict = {}

    def fake_urlopen(req, timeout=None):
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        return _FakeResponse(200, b"{}")

    monkeypatch.setattr(kb_webhook.urllib.request, "urlopen", fake_urlopen)
    kb_webhook.trigger_kb_sync(data, "知识库")
    assert "x-api-key" not in captured["headers"]


def test_webhook_writes_synced_when_service_confirms(kb_row, monkeypatch):
    mid, data = kb_row
    monkeypatch.setattr(settings, "KB_SYNC_WEBHOOK_URL", "https://sync.example.com/kb-sync")
    monkeypatch.setattr(
        kb_webhook.urllib.request,
        "urlopen",
        lambda req, timeout=None: _FakeResponse(
            200, json.dumps({"status": "done", "kb_file_path": "知识库/x.md"}).encode("utf-8")
        ),
    )
    kb_webhook.trigger_kb_sync(data, "知识库")
    row = _row(mid)
    assert row["kb_sync_status"] == "synced"
    assert row["kb_file_path"] == "知识库/x.md"
    assert row["kb_vault"] == "知识库"
    assert row["kb_synced_at"] is not None
    assert row["kb_sync_error"] is None


def test_webhook_marks_failed_on_http_error(kb_row, monkeypatch):
    mid, data = kb_row
    monkeypatch.setattr(settings, "KB_SYNC_WEBHOOK_URL", "https://sync.example.com/kb-sync")

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 500, "Server Error", {}, None)

    monkeypatch.setattr(kb_webhook.urllib.request, "urlopen", fake_urlopen)
    kb_webhook.trigger_kb_sync(data, "知识库")
    row = _row(mid)
    assert row["kb_sync_status"] == "failed"
    assert "500" in row["kb_sync_error"]


def test_webhook_marks_failed_on_timeout(kb_row, monkeypatch):
    mid, data = kb_row
    monkeypatch.setattr(settings, "KB_SYNC_WEBHOOK_URL", "https://sync.example.com/kb-sync")

    def fake_urlopen(req, timeout=None):
        raise TimeoutError("timed out")

    monkeypatch.setattr(kb_webhook.urllib.request, "urlopen", fake_urlopen)
    kb_webhook.trigger_kb_sync(data, "知识库")
    row = _row(mid)
    assert row["kb_sync_status"] == "failed"
    assert "TimeoutError" in row["kb_sync_error"]


def test_webhook_error_is_sanitized_and_truncated(kb_row, monkeypatch):
    mid, data = kb_row
    monkeypatch.setattr(settings, "KB_SYNC_WEBHOOK_URL", "https://sync.example.com/kb-sync")
    monkeypatch.setattr(settings, "KB_SYNC_API_KEY", "SUPER-SECRET-VALUE")

    def fake_urlopen(req, timeout=None):
        raise RuntimeError("boom SUPER-SECRET-VALUE " + "x" * 500)

    monkeypatch.setattr(kb_webhook.urllib.request, "urlopen", fake_urlopen)
    kb_webhook.trigger_kb_sync(data, "知识库")
    row = _row(mid)
    assert row["kb_sync_status"] == "failed"
    assert "SUPER-SECRET-VALUE" not in row["kb_sync_error"]
    assert "***" in row["kb_sync_error"]
    assert len(row["kb_sync_error"]) <= 200
