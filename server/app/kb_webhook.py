"""知识库同步 Webhook：把「移入知识库」的消息推给同步服务（东京侧 Obsidian 写入）。

设计要点：
- 只用标准库 urllib.request / urllib.error，不引入任何第三方依赖。
- 触发是「尽力而为」：失败只把状态与脱敏后的错误写回 messages，绝不抛出，
  避免后台任务把主请求流程带崩。
- 2xx 不等于同步完成：只有同步服务**显式**返回 status in (done, synced) 且带文件路径时
  才直接写回 synced；否则保持 pending，等同步服务通过
  `PATCH /api/agent/inbox/{id}/kb-sync` 回调写回结果。
- **任何日志都不得打印 KB_SYNC_API_KEY**；错误信息里若混入密钥也会被脱敏替换。
"""
import json
import urllib.error
import urllib.request

from . import database as db
from .config import settings
from .logs import get_logger

logger = get_logger("kb")

MAX_ERROR_LEN = 200
_NOT_CONFIGURED = "未配置知识库同步服务地址"


def _sanitize_error(text: str) -> str:
    """错误信息脱敏 + 截断：去掉换行、抹掉可能混入的 API Key、限制 200 字以内"""
    msg = str(text or "").strip().replace("\r", " ").replace("\n", " ")
    key = settings.KB_SYNC_API_KEY
    if key:
        msg = msg.replace(key, "***")
    return msg[:MAX_ERROR_LEN]


def _mark_failed(message_id, error: str) -> None:
    """把同步失败状态写回数据库（不改动 archived_at 与正文）"""
    with db.get_conn() as conn:
        conn.execute(
            "UPDATE messages SET kb_sync_status = 'failed', kb_sync_error = ?, updated_at = ? "
            "WHERE id = ?",
            (error, db.utcnow(), message_id),
        )


def _mark_synced(message_id, vault_name: str, file_path: str) -> None:
    """同步服务显式确认完成时，直接写回 synced 与文件路径"""
    now = db.utcnow()
    with db.get_conn() as conn:
        conn.execute(
            "UPDATE messages SET kb_sync_status = 'synced', kb_vault = ?, kb_file_path = ?, "
            "kb_synced_at = ?, kb_sync_error = NULL, updated_at = ? WHERE id = ?",
            (vault_name, file_path, now, now, message_id),
        )


def trigger_kb_sync(message_data: dict, vault_name: str) -> None:
    """把一条消息 POST 给知识库同步服务，并按结果维护 kb_sync_status。

    本函数在 BackgroundTasks 里执行，**不会抛出异常**。
    """
    message_id = message_data.get("id")

    # 未配置同步服务：不做任何外发请求，直接标记失败并说明原因
    if not settings.KB_SYNC_WEBHOOK_URL:
        _mark_failed(message_id, _NOT_CONFIGURED)
        logger.warning(
            "知识库同步：未配置 KB_SYNC_WEBHOOK_URL，message_id=%s 标记为 failed", message_id
        )
        return

    payload = {
        "message_id": message_id,
        "vault_name": vault_name,
        "title": message_data.get("title", ""),
        "content": message_data.get("content", ""),
        "source": message_data.get("source", ""),
        "url": message_data.get("url", ""),
        "tags": message_data.get("tags") or [],
        "extra": message_data.get("extra") or {},
        "created_at": message_data.get("created_at", ""),
    }

    headers = {"Content-Type": "application/json"}
    if settings.KB_SYNC_API_KEY:
        headers["X-API-Key"] = settings.KB_SYNC_API_KEY

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        settings.KB_SYNC_WEBHOOK_URL, data=body, headers=headers, method="POST"
    )

    status_code: int | None = None
    raw = ""
    try:
        with urllib.request.urlopen(request, timeout=settings.KB_SYNC_TIMEOUT_SEC) as resp:
            status_code = int(getattr(resp, "status", None) or resp.getcode())
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - 读不到响应体不影响失败标记
            detail = ""
        err = _sanitize_error(f"HTTP {exc.code}: {detail or exc.reason}")
        _mark_failed(message_id, err)
        logger.warning("知识库同步失败：message_id=%s %s", message_id, err)
        return
    except Exception as exc:  # noqa: BLE001 - 网络 / 超时 / DNS 等一律记为 failed
        err = _sanitize_error(f"{type(exc).__name__}: {exc}")
        _mark_failed(message_id, err)
        logger.warning("知识库同步异常：message_id=%s %s", message_id, err)
        return

    if status_code is None or not (200 <= status_code < 300):
        err = _sanitize_error(f"HTTP {status_code}: {raw}")
        _mark_failed(message_id, err)
        logger.warning("知识库同步失败：message_id=%s %s", message_id, err)
        return

    # 2xx：解析响应体，只有显式「已完成 + 带文件路径」才直接写回 synced
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}

    status = str(data.get("status") or "").strip().lower()
    file_path = data.get("kb_file_path") or data.get("file_path")
    if status in ("done", "synced") and file_path:
        _mark_synced(message_id, vault_name, str(file_path))
        logger.info("知识库同步完成：message_id=%s file=%s", message_id, file_path)
        return

    logger.info(
        "知识库同步已受理：message_id=%s status=%s，等待同步服务回调写回",
        message_id,
        status or "pending",
    )
