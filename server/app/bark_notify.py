"""Bark 角标指示器：iOS 主屏 Bark 图标角标 = 小程序「未读」数量（静默、不弹横幅）。

设计要点：
- 只用标准库 urllib.request / urllib.error，不引入任何第三方依赖。
- 所有推送统一 passive + isArchive=0 + badge；保留 title/body/group，通知中心可辨识。
- 推送跑在守护线程里（超时 8 秒），**不阻塞请求**；任何异常只 logger.warning 一行，
  绝不抛到请求线程、绝不影响入库返回。
- BARK_PUSH_URL 或 BARK_DEVICE_KEY 任一为空 = 未配置：直接 return，
  不报错、不打任何日志。
- 用模块级 _last_badge 记住「上一次成功推送的 badge 值」（进程内存，不入库）：
  未读数没变就不重复推同一个数字。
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

# 请求超时（秒）：8 而不是 3 —— NAS 在家庭网络、每次 urlopen 都新建 TLS 连接，
# 实测握手 + RTT 在 0.5–1.5s，3 秒余量不足以抗抖动；推送跑在守护线程里、不阻塞入库，
# 拉长超时没有代价。故意不做自动重试：客户端超时 ≠ 没送达。
TIMEOUT_SEC = 8

# 通知固定字段：静默、不留历史，但要看得出是什么
TITLE = "AI 收件箱"
GROUP = "ai-inbox"
LEVEL = "passive"   # 不弹横幅、不响、不亮屏
IS_ARCHIVE = 0      # 不进 Bark App 的消息历史

# 没有 source（或只有空白）时的兜底文案
FALLBACK_BODY = "新消息"

# source → 中文友好名；映射不出来就原样用 source 字符串。
# 名单取自线上库实际出现过的 source（2026-12-13 统计）；新增来源请先查库再补，不要凭空加。
# 例外：告警类 source 走的是失败路径，线上库里平时 0 条属正常，必须预先映射 ——
# 否则真出事时手机只会弹出「podcast-sync-warning · 新消息」，看不出是告警。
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

# 上一次「成功推送」的 badge 值（进程内存，不入库）。None = 本进程尚未成功推送过。
# 只在 _push() 收到 HTTP 200 后更新；未配置时永远是 None，因此每次调用都会走 _spawn，
# 而 _spawn 会静默返回，不打日志。
_last_badge: int | None = None


def _sanitize(text: str) -> str:
    """错误信息脱敏 + 截断：压成一行、抹掉可能混入的设备密钥、限制 200 字以内"""
    msg = str(text or "").strip().replace("\r", " ").replace("\n", " ")
    key = str(settings.BARK_DEVICE_KEY or "").strip()
    if key:
        msg = msg.replace(key, "***")
    return msg[:MAX_ERROR_LEN]


def _is_muted(extra: Any) -> bool:
    """静音开关：extra 是 dict 且 extra.get("notify") is False → 不发角标同步"""
    return isinstance(extra, dict) and extra.get("notify") is False


def _build_body(source: Any) -> str:
    """新消息文案：{来源友好名} · 新消息；没有 source 就只发「新消息」"""
    raw = str(source or "").strip()
    if not raw:
        return FALLBACK_BODY
    return f"{SOURCE_LABELS.get(raw, raw)} · 新消息"


def _badge_body(n: int) -> str:
    """角标同步短文案：归零「已全部读完」，否则「未读 {n}」"""
    return "已全部读完" if n == 0 else f"未读 {n}"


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


def _push(body: str, badge: int = 0) -> None:
    """同步推一条 Bark 静默角标。**只在后台线程里调用**，任何异常只记一行 warning。"""
    global _last_badge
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
        "isArchive": IS_ARCHIVE,
        "badge": int(badge),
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
        # 只有真正推送成功才记住这个 badge，避免失败值污染去重判断
        _last_badge = int(badge)
        # 日志带 badge，便于 docker logs 直接核对「角标 = 未读数」是否生效
        logger.info("Bark 提醒已发送：badge=%s · %s", badge, body)
    except urllib.error.HTTPError as exc:
        logger.warning("Bark 提醒失败：HTTP %s", exc.code)
    except Exception as exc:  # noqa: BLE001 - 网络 / 超时 / DNS 等一律只记一行，绝不抛出
        logger.warning("Bark 提醒异常：%s", _sanitize(f"{type(exc).__name__}: {exc}"))


def _spawn(body: str, badge: int = 0) -> None:
    """起一个守护线程发静默角标，立即返回；未配置就什么都不做（不打日志）"""
    if not _configured():
        return
    try:
        threading.Thread(
            target=_push, args=(body, badge), name="bark-notify", daemon=True
        ).start()
    except Exception as exc:  # noqa: BLE001 - 连线程都起不来也不能影响入库返回
        logger.warning("Bark 提醒未启动：%s", _sanitize(f"{type(exc).__name__}: {exc}"))


def sync_badge(unread_count: int, body: str | None = None) -> None:
    """未读数变化时的静默角标同步入口（立即返回，实际推送在守护线程里）。

    - unread_count：变更后重新查出的未读数（口径 = /api/stats 的 is_read=0）。
    - body：通知中心文案；缺省用短文案「未读 {n}」，归零为「已全部读完」。
    - 与上一次成功推送的 badge 相同则跳过，避免重复推同一个数字；归零也照常推。
    """
    global _last_badge
    n = max(0, int(unread_count))
    if _last_badge == n:
        return
    _spawn(body if body is not None else _badge_body(n), n)


def notify_new_message(source: Any = None, extra: Any = None, unread_count: int = 0) -> None:
    """单条入库成功后的角标入口：badge = 入库后的未读数（立即返回）"""
    if _is_muted(extra):
        return
    sync_badge(unread_count, body=_build_body(source))


def notify_batch(items: Iterable[tuple[Any, Any]], unread_count: int = 0) -> None:
    """批量入库后的角标入口：一次请求最多推一条，badge = 入库后的未读数。

    items 是 [(source, extra), ...]。被静音（extra.notify is False）的条目不计入文案；
    全部被静音时直接跳过。
    """
    count = sum(1 for _source, extra in items if not _is_muted(extra))
    if count <= 0:
        return
    sync_badge(unread_count, body=f"{count} 条新消息")
