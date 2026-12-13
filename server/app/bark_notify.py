"""Bark 提醒：入库成功后异步推一条 iOS 系统通知（只提醒，不带正文）。

设计要点：
- 只用标准库 urllib.request / urllib.error，不引入任何第三方依赖。
- 推送跑在守护线程里（超时 8 秒），**不阻塞入库请求的响应**。
- 触发是「尽力而为」：任何异常（网络 / 超时 / HTTP 非 200）只 logger.warning 一行，
  绝不抛到请求线程、绝不影响入库返回。
- BARK_PUSH_URL 或 BARK_DEVICE_KEY 任一为空 = 未配置：直接 return，
  不报错、不打任何日志。
- 通知里只有「来源友好名 · 新消息」，**绝不含标题与正文**：正文仍然去小程序看。
- 任何日志都不得打印 BARK_DEVICE_KEY；异常信息里若混入密钥会被脱敏替换。
"""
import json
import threading
import urllib.error
import urllib.request
from typing import Any, Iterable

from .config import settings
from .logs import get_logger

logger = get_logger("bark")

# 请求超时（秒）：短超时，避免后台线程长期挂在网络上
# NAS 家庭网络下每次 urlopen 都新建 TLS 连接（握手+RTT 实测 0.5–1.5s），3 秒余量不足抗抖动；守护线程不阻塞入库响应，拉长超时无代价
TIMEOUT_SEC = 8

# 通知固定字段
TITLE = "AI 收件箱"
GROUP = "ai-inbox"
LEVEL = "active"

# 没有 source（或只有空白）时的兜底文案
FALLBACK_BODY = "新消息"

# source → 中文友好名；映射不出来就原样用 source 字符串。
# 名单取自线上库实际出现过的 source（2026-12-13 统计）；新增来源请先查库再补，不要凭空加。
SOURCE_LABELS: dict[str, str] = {
    "podcast-youtube": "油管播客",
    "podcast-bilibili": "B站播客",
    "podcast-douyin": "抖音播客",
    "memory-vector": "记忆向量化",
    "github-actions-failure": "工作流失败",
    "podcast-sync-warning": "同步告警",
    "gemini": "Gemini 资讯",
    "gt-research": "GT 调研",
    "quark-monitor": "夸克监控",
    "qas": "QAS 日报",
    "workbuddy-checkin": "WorkBuddy 签到",
    "ios-clip": "iOS 剪藏",
}

MAX_ERROR_LEN = 200


def _sanitize(text: str) -> str:
    """错误信息脱敏 + 截断：压成一行、抹掉可能混入的设备密钥、限制 200 字以内"""
    msg = str(text or "").strip().replace("\r", " ").replace("\n", " ")
    key = str(settings.BARK_DEVICE_KEY or "").strip()
    if key:
        msg = msg.replace(key, "***")
    return msg[:MAX_ERROR_LEN]


def _is_muted(extra: Any) -> bool:
    """静音开关：extra 是 dict 且 extra.get("notify") is False → 不发提醒"""
    return isinstance(extra, dict) and extra.get("notify") is False


def _build_body(source: Any) -> str:
    """单条通知文案：{来源友好名} · 新消息；没有 source 就只发「新消息」"""
    raw = str(source or "").strip()
    if not raw:
        return FALLBACK_BODY
    return f"{SOURCE_LABELS.get(raw, raw)} · 新消息"


def _endpoint() -> tuple[str, str] | None:
    """返回 (push_url, device_key)；任一为空 / 纯空白都算未配置 → None"""
    url = str(settings.BARK_PUSH_URL or "").strip()
    key = str(settings.BARK_DEVICE_KEY or "").strip()
    if not url or not key:
        return None
    return url, key


def _configured() -> bool:
    """BARK_PUSH_URL 与 BARK_DEVICE_KEY 都非空才算配置好"""
    return _endpoint() is not None


def _push(body: str) -> None:
    """同步推一条 Bark 通知。**只在后台线程里调用**，任何异常只记一行 warning。"""
    endpoint = _endpoint()
    if endpoint is None:
        return
    push_url, device_key = endpoint
    payload = {
        "device_key": device_key,
        "title": TITLE,
        "body": body,
        "group": GROUP,
        "level": LEVEL,
    }
    try:
        request = urllib.request.Request(
            push_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_SEC) as resp:
            status_code = int(getattr(resp, "status", None) or resp.getcode())
            resp.read()
        if status_code != 200:
            logger.warning("Bark 提醒失败：HTTP %s", status_code)
            return
        logger.info("Bark 提醒已发送：%s", body)
    except urllib.error.HTTPError as exc:
        logger.warning("Bark 提醒失败：HTTP %s", exc.code)
    except Exception as exc:  # noqa: BLE001 - 网络 / 超时 / DNS 等一律只记一行，绝不抛出
        logger.warning("Bark 提醒异常：%s", _sanitize(f"{type(exc).__name__}: {exc}"))


def _spawn(body: str) -> None:
    """起一个守护线程发提醒，立即返回；未配置就什么都不做（不打日志）"""
    if not _configured():
        return
    try:
        threading.Thread(
            target=_push, args=(body,), name="bark-notify", daemon=True
        ).start()
    except Exception as exc:  # noqa: BLE001 - 连线程都起不来也不能影响入库返回
        logger.warning("Bark 提醒未启动：%s", _sanitize(f"{type(exc).__name__}: {exc}"))


def notify_new_message(source: Any = None, extra: Any = None) -> None:
    """单条入库成功后的提醒入口（立即返回，实际推送在守护线程里）"""
    if _is_muted(extra):
        return
    _spawn(_build_body(source))


def notify_batch(items: Iterable[tuple[Any, Any]]) -> None:
    """批量入库成功后的提醒入口：一次请求最多发一条「N 条新消息」。

    items 是 [(source, extra), ...]。被静音（extra.notify is False）的条目不计入 N；
    全部被静音时直接跳过，一条都不发。
    """
    count = sum(1 for _source, extra in items if not _is_muted(extra))
    if count <= 0:
        return
    _spawn(f"{count} 条新消息")
