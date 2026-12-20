"""bark_notify 单元测试：文案映射、超时常量、静音开关、失败兜底。

全程不触网、不读真实配置：urlopen 被 autouse fixture 打桩，settings 里的 BARK_* 换成
测试值，所以无论在容器里还是本机跑，都不会真的发出一条 Bark。
"""
import json
import logging
import sys
from pathlib import Path

import pytest

# 把项目根目录（app 包所在目录）塞进 sys.path：`pytest` 与 `python -m pytest` 都能导入 app
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import bark_notify  # noqa: E402

# 已知 source → 中文友好名（与线上库出现过的 source 对齐；新增来源先查库再补）
EXPECTED_LABELS = [
    ("podcast-youtube", "油管播客"),
    ("podcast-bilibili", "B站播客"),
    ("podcast-douyin", "抖音播客"),
    ("memory-vector", "记忆向量化"),
    ("github-actions-failure", "工作流失败"),
    ("podcast-sync-warning", "同步告警"),
    ("gemini", "Gemini 资讯"),
    ("gt-research", "GT 调研"),
    ("quark-monitor", "夸克监控"),
    ("qas", "QAS 日报"),
    ("workbuddy-checkin", "WorkBuddy 签到"),
    ("ios-clip", "iOS 剪藏"),
    ("quick-chat-research", "语音 GT 调研"),
    ("tokyo-cli-selfupdate", "CLI 更新"),
    ("cli-mirror", "CLI 镜像"),
    ("agentphone", "AgentPhone"),
]


class _FakeResponse:
    """够用的 urlopen 返回值：支持 with / .status / .getcode() / .read()"""

    def __init__(self, status: int = 200) -> None:
        self.status = status

    def read(self) -> bytes:
        return b'{"code":200}'

    def getcode(self) -> int:
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *exc_info) -> bool:
        return False


class _Recorder:
    """顶替 urllib.request.urlopen：记录每次调用，按需返回非 200 或抛异常。"""

    def __init__(self) -> None:
        self.status = 200
        self.exc: BaseException | None = None
        self.calls: list[dict] = []

    def __call__(self, request, timeout=None):
        self.calls.append({"request": request, "timeout": timeout})
        if self.exc is not None:
            raise self.exc
        return _FakeResponse(status=self.status)


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    """每个用例：测试用 Bark 配置 + 打桩 urlopen，杜绝真实外发。"""
    monkeypatch.setattr(bark_notify.settings, "BARK_PUSH_URL", "https://bark.test/push", raising=False)
    monkeypatch.setattr(bark_notify.settings, "BARK_DEVICE_KEY", "test-device-key", raising=False)
    # 每个用例从「尚未推送过」开始，避免上一个用例的成功值影响去重判断
    monkeypatch.setattr(bark_notify, "_last_badge", None, raising=False)
    recorder = _Recorder()
    monkeypatch.setattr(bark_notify.urllib.request, "urlopen", recorder)
    return recorder


@pytest.fixture
def bark_logs():
    """抓 bark logger 的记录（ai_inbox 这棵树的 propagate=False，caplog 抓不到）。"""
    records: list[logging.LogRecord] = []

    class _Handler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Handler()
    logger = bark_notify.logger
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        yield records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)


# --------------------------------------------------------------------------- #
# 文案与映射表
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("source, label", EXPECTED_LABELS)
def test_build_body_uses_friendly_label(source, label):
    assert bark_notify._build_body(source) == label


def test_build_body_alert_source_is_mapped():
    """告警类 source 平时 0 条，必须预先映射，否则真出事时看不出是告警"""
    assert bark_notify._build_body("podcast-sync-warning") == "同步告警"


@pytest.mark.parametrize("source", [None, "", "   ", 0, False])
def test_build_body_without_source_falls_back(source):
    assert bark_notify._build_body(source) == bark_notify.FALLBACK_BODY == "新消息"


def test_build_body_unknown_source_kept_verbatim():
    assert bark_notify._build_body("brand-new-source") == "brand-new-source"


def test_source_labels_table_is_sane():
    labels = bark_notify.SOURCE_LABELS
    assert labels, "映射表不能为空"
    for source, label in labels.items():
        assert isinstance(source, str) and source and source.strip() == source
        assert isinstance(label, str) and label and label.strip() == label
        assert len(label) <= 12, f"{source} 的中文名超过 12 字：{label}"
    assert len(set(labels.values())) == len(labels), "中文名不能重复"
    for source, label in EXPECTED_LABELS:
        assert labels.get(source) == label, f"{source} 缺少映射或映射被改动"
    assert labels["podcast-sync-warning"] == "同步告警"


# --------------------------------------------------------------------------- #
# 超时：8 秒，且不做自动重试
# --------------------------------------------------------------------------- #
def test_timeout_sec_is_8():
    """3 秒余量不足以抗家庭网络抖动；守护线程不阻塞入库，拉长没有代价"""
    assert bark_notify.TIMEOUT_SEC == 8


def test_push_passes_timeout_sec_to_urlopen(isolate):
    bark_notify._push("同步告警 · 新消息")
    assert len(isolate.calls) == 1
    assert isolate.calls[0]["timeout"] == bark_notify.TIMEOUT_SEC == 8


def test_push_timeout_never_raises_and_never_retries(isolate, bark_logs):
    """客户端超时 ≠ 没送达（服务端可能已返回 200），所以绝不能自动重试"""
    isolate.exc = TimeoutError("The read operation timed out")
    bark_notify._push("同步告警 · 新消息")  # 不允许抛到调用方
    assert len(isolate.calls) == 1, "超时后不得重试，否则会重复通知"
    messages = [r.getMessage() for r in bark_logs]
    assert any("Bark 提醒异常：TimeoutError" in m for m in messages)


# --------------------------------------------------------------------------- #
# _push：成功 / 非 200 / HTTPError
# --------------------------------------------------------------------------- #
def test_push_success_logs_sent_line(isolate, bark_logs):
    bark_notify._push("同步告警 · 新消息")
    request = isolate.calls[0]["request"]
    assert request.full_url == "https://bark.test/push"
    assert request.get_method() == "POST"
    payload = json.loads(request.data.decode("utf-8"))
    assert payload == {
        "device_key": "test-device-key",
        "title": bark_notify.TITLE,
        "body": "同步告警 · 新消息",
        "group": bark_notify.GROUP,
        "level": "passive",
        "isArchive": 0,
        "badge": 0,
    }
    sent = [r.getMessage() for r in bark_logs if r.levelno == logging.INFO]
    assert sent == ["Bark 提醒已发送：badge=0 · 同步告警 · 新消息"]


def test_push_non_200_logs_warning(isolate, bark_logs):
    isolate.status = 500
    bark_notify._push("新消息")
    messages = [(r.levelno, r.getMessage()) for r in bark_logs]
    assert (logging.WARNING, "Bark 提醒失败：HTTP 500") in messages
    assert not any(level == logging.INFO for level, _ in messages)


def test_push_http_error_logs_warning(isolate, bark_logs):
    isolate.exc = bark_notify.urllib.error.HTTPError(
        "https://bark.test/push", 502, "Bad Gateway", None, None
    )
    bark_notify._push("新消息")
    assert any(r.getMessage() == "Bark 提醒失败：HTTP 502" for r in bark_logs)


def test_push_never_logs_device_key(isolate, bark_logs):
    isolate.exc = RuntimeError("boom test-device-key")
    bark_notify._push("新消息")
    joined = " ".join(r.getMessage() for r in bark_logs)
    assert "test-device-key" not in joined and "***" in joined


# --------------------------------------------------------------------------- #
# 脱敏 / 配置判定
# --------------------------------------------------------------------------- #
def test_sanitize_masks_key_flattens_and_truncates(monkeypatch):
    monkeypatch.setattr(bark_notify.settings, "BARK_DEVICE_KEY", "secret-key", raising=False)
    out = bark_notify._sanitize("boom secret-key\nsecond line")
    assert "secret-key" not in out and "***" in out
    assert "\n" not in out and "\r" not in out
    assert len(bark_notify._sanitize("x" * 500)) == bark_notify.MAX_ERROR_LEN


@pytest.mark.parametrize(
    "url, key, configured",
    [
        ("https://bark.test/push", "k", True),
        ("https://bark.test/push", "  ", False),
        ("", "k", False),
        (None, None, False),
    ],
)
def test_endpoint_and_configured(monkeypatch, url, key, configured):
    monkeypatch.setattr(bark_notify.settings, "BARK_PUSH_URL", url, raising=False)
    monkeypatch.setattr(bark_notify.settings, "BARK_DEVICE_KEY", key, raising=False)
    assert bark_notify._configured() is configured
    assert (bark_notify._endpoint() is not None) is configured


# --------------------------------------------------------------------------- #
# 入口：静音 / 批量 / 线程
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "extra, muted",
    [
        ({"notify": False}, True),
        ({"notify": True}, False),
        ({}, False),
        (None, False),
        ("notify", False),
        ({"notify": 0}, False),
    ],
)
def test_is_muted(extra, muted):
    assert bark_notify._is_muted(extra) is muted


def test_notify_new_message_muted_does_not_spawn(monkeypatch):
    spawned: list[str] = []
    monkeypatch.setattr(bark_notify, "_spawn", spawned.append)
    bark_notify.notify_new_message("podcast-sync-warning", {"notify": False})
    assert spawned == []


def test_notify_new_message_spawns_friendly_body(monkeypatch):
    spawned: list[tuple] = []
    monkeypatch.setattr(
        bark_notify,
        "_spawn",
        lambda body, badge=0, **kw: spawned.append((body, badge, kw)),
    )
    bark_notify.notify_new_message("podcast-sync-warning", None, unread_count=3)
    assert spawned == [
        ("同步告警", 3, {"level": "active", "is_archive": 1})
    ]


def test_notify_batch_counts_only_unmuted(monkeypatch):
    spawned: list[tuple] = []
    monkeypatch.setattr(
        bark_notify,
        "_spawn",
        lambda body, badge=0, **kw: spawned.append((body, badge, kw)),
    )
    bark_notify.notify_batch(
        [("a", None), ("b", {"notify": False}), ("c", {})], unread_count=5
    )
    assert spawned == [("a、c", 5, {"level": "active", "is_archive": 1})]


def test_notify_batch_uses_friendly_labels_and_dedupes(monkeypatch):
    spawned: list[tuple] = []
    monkeypatch.setattr(
        bark_notify,
        "_spawn",
        lambda body, badge=0, **kw: spawned.append((body, badge, kw)),
    )
    bark_notify.notify_batch(
        [("gemini", None), ("gemini", {}), ("podcast-youtube", None)], unread_count=2
    )
    assert spawned == [("Gemini 资讯、油管播客", 2, {"level": "active", "is_archive": 1})]


def test_notify_batch_all_muted_sends_nothing(monkeypatch):
    spawned: list[tuple] = []
    monkeypatch.setattr(bark_notify, "_spawn", lambda *a, **k: spawned.append((a, k)))
    bark_notify.notify_batch([("a", {"notify": False})])
    assert spawned == []


def test_spawn_starts_daemon_thread(monkeypatch):
    started: list[tuple] = []

    class _FakeThread:
        def __init__(self, target=None, args=(), kwargs=None, name=None, daemon=None):
            started.append((target, args, kwargs, name, daemon))

        def start(self):
            pass

    monkeypatch.setattr(bark_notify.threading, "Thread", _FakeThread)
    bark_notify._spawn("同步告警", 4, level="active", is_archive=1)
    assert len(started) == 1
    target, args, kwargs, name, daemon = started[0]
    assert target is bark_notify._push
    assert args == ("同步告警", 4)
    assert kwargs == {"level": "active", "is_archive": 1}
    assert name == "bark-notify" and daemon is True


def test_spawn_unconfigured_starts_no_thread(monkeypatch):
    monkeypatch.setattr(bark_notify.settings, "BARK_PUSH_URL", "", raising=False)
    started: list[tuple] = []

    class _FakeThread:
        def __init__(self, target=None, args=(), kwargs=None, name=None, daemon=None):
            started.append((target, args, kwargs, name, daemon))

        def start(self):
            pass

    monkeypatch.setattr(bark_notify.threading, "Thread", _FakeThread)
    bark_notify._spawn("新消息")
    assert started == []


# --------------------------------------------------------------------------- #
# 角标指示器：载荷契约 / 角标=未读数 / 去重 / 归零
# --------------------------------------------------------------------------- #
def _sync_push(monkeypatch):
    """把 _spawn 改成同步调用 _push：urlopen 已被 isolate 打桩不会真出网，
    同时 _push 收到 200 后会更新 _last_badge，便于验证去重。"""
    monkeypatch.setattr(
        bark_notify,
        "_spawn",
        lambda body, badge=0, **kw: bark_notify._push(body, badge, **kw),
    )


def test_payload_contract_is_silent_badge(isolate):
    """统一 passive + isArchive=0 + badge 整数，且保留 title/body/group 不为空"""
    bark_notify._push("未读 7", 7)
    assert len(isolate.calls) == 1
    payload = json.loads(isolate.calls[0]["request"].data.decode("utf-8"))
    assert payload["level"] == "passive"
    assert payload["isArchive"] == 0
    assert isinstance(payload["badge"], int) and not isinstance(payload["badge"], bool)
    assert payload["badge"] == 7
    assert payload["title"] == bark_notify.TITLE and payload["title"]
    assert payload["body"] == "未读 7" and payload["body"]
    assert payload["group"] == bark_notify.GROUP and payload["group"]


def test_badge_equals_unread_count(isolate, monkeypatch):
    """新消息推送的 badge = 入库后的未读数（由 main.py 查询后传入），且弹横幅 + 进历史"""
    _sync_push(monkeypatch)
    bark_notify.notify_new_message("podcast-youtube", None, unread_count=7)
    payload = json.loads(isolate.calls[0]["request"].data.decode("utf-8"))
    assert payload["badge"] == 7
    assert payload["body"] == "油管播客"
    assert payload["level"] == "active"
    assert payload["isArchive"] == 1


def test_sync_badge_stays_silent(isolate, monkeypatch):
    """已读 / 删除后的角标同步必须保持 passive + isArchive=0，不弹横幅、不进历史"""
    _sync_push(monkeypatch)
    bark_notify.sync_badge(3)
    payload = json.loads(isolate.calls[0]["request"].data.decode("utf-8"))
    assert payload["level"] == "passive"
    assert payload["isArchive"] == 0
    assert payload["badge"] == 3
    assert payload["body"] == "未读 3"


def test_sync_badge_skips_unchanged_value(isolate, monkeypatch):
    """未读数未变时不重复推：第二次 sync_badge(7) 不应产生第二次 urlopen"""
    _sync_push(monkeypatch)
    bark_notify.sync_badge(7)
    bark_notify.sync_badge(7)
    assert len(isolate.calls) == 1


def test_sync_badge_uses_short_body(isolate, monkeypatch):
    """角标同步用短文案「未读 {n}」"""
    _sync_push(monkeypatch)
    bark_notify.sync_badge(3)
    payload = json.loads(isolate.calls[0]["request"].data.decode("utf-8"))
    assert payload["body"] == "未读 3"


def test_sync_badge_pushes_zero(isolate, monkeypatch):
    """未读归零同样要推：badge=0、body「已全部读完」"""
    _sync_push(monkeypatch)
    bark_notify.sync_badge(0)
    payload = json.loads(isolate.calls[0]["request"].data.decode("utf-8"))
    assert payload["badge"] == 0
    assert payload["body"] == "已全部读完"


def test_sync_badge_pushes_again_when_value_changes(isolate, monkeypatch):
    """未读数变化时必须再推一条（7 -> 0）"""
    _sync_push(monkeypatch)
    bark_notify.sync_badge(7)
    bark_notify.sync_badge(0)
    assert len(isolate.calls) == 2
    badges = [
        json.loads(c["request"].data.decode("utf-8"))["badge"] for c in isolate.calls
    ]
    assert badges == [7, 0]


def test_push_failure_does_not_poison_last_badge(isolate, monkeypatch):
    """推送失败不能记住 badge；下次同值仍要重试"""
    _sync_push(monkeypatch)
    isolate.status = 500
    bark_notify.sync_badge(7)  # 失败，_last_badge 保持 None
    assert isolate.calls[0]["request"].full_url == "https://bark.test/push"
    isolate.status = 200
    bark_notify.sync_badge(7)  # 同值仍应重试
    assert len(isolate.calls) == 2


# --------------------------------------------------------------------------- #
# 新消息横幅不受 _last_badge 去重限制（2026-12-20 线上问题：剪藏未读=0 被吞）
# --------------------------------------------------------------------------- #
def test_alert_pushes_even_when_badge_unchanged(isolate, monkeypatch):
    """_last_badge 已是 0（例如之前推过归零）时，新消息横幅仍必须推送"""
    _sync_push(monkeypatch)
    bark_notify.sync_badge(0)
    assert bark_notify._last_badge == 0
    bark_notify.notify_new_message("ios-clip", None, unread_count=0)
    assert len(isolate.calls) == 2
    payload = json.loads(isolate.calls[1]["request"].data.decode("utf-8"))
    assert payload["badge"] == 0
    assert payload["body"] == "iOS 剪藏"
    assert payload["level"] == "active"
    assert payload["isArchive"] == 1


def test_alert_batch_pushes_even_when_badge_unchanged(isolate, monkeypatch):
    """批量新消息在 badge 未变时同样推送，且先前的横幅不压掉后续横幅"""
    _sync_push(monkeypatch)
    bark_notify.sync_badge(3)
    bark_notify.notify_batch([("ios-clip", None)], unread_count=3)
    bark_notify.notify_new_message("ios-clip", None, unread_count=3)
    assert len(isolate.calls) == 3
    for call in isolate.calls[1:]:
        payload = json.loads(call["request"].data.decode("utf-8"))
        assert payload["badge"] == 3
        assert payload["level"] == "active"
        assert payload["isArchive"] == 1


def test_alert_updates_last_badge_after_200(isolate, monkeypatch):
    """新消息横幅推送成功后更新 _last_badge，且随后同 badge 的静默同步仍被跳过"""
    _sync_push(monkeypatch)
    bark_notify.notify_new_message("ios-clip", None, unread_count=2)
    assert bark_notify._last_badge == 2
    bark_notify.sync_badge(2)
    assert len(isolate.calls) == 1


def test_alert_failure_keeps_last_badge(isolate, monkeypatch):
    """新消息横幅失败（非 200）不更新 _last_badge，也不影响下次静默同步去重"""
    _sync_push(monkeypatch)
    bark_notify.sync_badge(0)
    assert bark_notify._last_badge == 0
    isolate.status = 500
    bark_notify.notify_new_message("ios-clip", None, unread_count=0)
    assert bark_notify._last_badge == 0
    isolate.status = 200
    bark_notify.sync_badge(0)  # 仍是 0，跳过
    assert len(isolate.calls) == 2


def test_sync_badge_skips_after_alert_same_badge_unchanged(isolate, monkeypatch):
    """alert 之后 sync_badge 同值仍跳过，只有 alert 能突破去重"""
    _sync_push(monkeypatch)
    bark_notify.notify_new_message("ios-clip", None, unread_count=0)
    bark_notify.sync_badge(0)
    assert len(isolate.calls) == 1


def test_muted_alert_still_skips_even_when_not_deduped(isolate, monkeypatch):
    """静音的新消息即使不走 badge 去重也必须跳过"""
    _sync_push(monkeypatch)
    bark_notify.sync_badge(0)
    bark_notify.notify_new_message("ios-clip", {"notify": False}, unread_count=0)
    bark_notify.notify_batch([("ios-clip", {"notify": False})], unread_count=0)
    assert len(isolate.calls) == 1

