"""Bark 提醒钩子离线测试：文案 / 载荷 / 静音 / 批量聚合 / 未配置静默 / 异常不外泄。

全部用临时 SQLite（tmp_path），不发任何真实网络请求（bark_notify 的 urlopen
一律被 monkeypatch 替换），也不起真实线程（_spawn 换成同步记录器）。
"""
import json
import logging
import os
import sys
import tempfile
import urllib.error
from pathlib import Path

import pytest

# 必须在导入 app.config 之前指定 DB_PATH，避免在 server/ 下生成 data/ 目录
_BOOTSTRAP_DIR = tempfile.mkdtemp(prefix="ai_inbox_bark_test_")
os.environ["DB_PATH"] = os.path.join(_BOOTSTRAP_DIR, "bootstrap.db")

SERVER_DIR = Path(__file__).resolve().parent.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app import bark_notify  # noqa: E402
from app import database as db  # noqa: E402
from app import kb_webhook  # noqa: E402
from app import main as main_module  # noqa: E402
from app.config import settings  # noqa: E402


def agent_headers() -> dict:
    return {"X-API-Key": sorted(settings.AGENT_API_KEYS)[0]}


class _FakeResponse:
    def __init__(self, status: int = 200, body: bytes = b'{"code":200}'):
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


class _LogCapture(logging.Handler):
    """直接挂在 ai_inbox 上：业务 logger 的 propagate=False，caplog 抓不到。"""

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture()
def log_capture():
    handler = _LogCapture()
    logger = logging.getLogger("ai_inbox")
    logger.addHandler(handler)
    try:
        yield handler
    finally:
        logger.removeHandler(handler)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """每个用例一个全新的临时库 + 被 mock 掉的知识库同步与 Bark 派发"""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "inbox.db"))
    db.init_db()
    monkeypatch.setattr(kb_webhook, "trigger_kb_sync", lambda data, vault: None)
    spawned: list[str] = []
    monkeypatch.setattr(bark_notify, "_spawn", spawned.append)
    c = TestClient(main_module.app)
    c.spawned = spawned
    return c


@pytest.fixture()
def configured(monkeypatch):
    """把 Bark 配成「已配置」，urlopen 仍由各用例自己替换"""
    monkeypatch.setattr(settings, "BARK_PUSH_URL", "https://bark.example.com/push")
    monkeypatch.setattr(settings, "BARK_DEVICE_KEY", "unit-test-device-key")


# ---------------------------------------------------------------------------
# 1. 文案：来源友好名 / 原样回退 / 无 source
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "source,expected",
    [
        ("podcast-youtube", "油管播客 · 新消息"),
        ("podcast-bilibili", "B站播客 · 新消息"),
        ("memory-vector", "记忆向量化 · 新消息"),
        ("github-actions-failure", "工作流失败 · 新消息"),
        ("podcast-sync-warning", "同步告警 · 新消息"),
        ("podcast-douyin", "抖音播客 · 新消息"),
        ("gemini", "Gemini 资讯 · 新消息"),
        ("gt-research", "GT 调研 · 新消息"),
        ("quark-monitor", "夸克监控 · 新消息"),
        ("qas", "QAS 日报 · 新消息"),
        ("workbuddy-checkin", "WorkBuddy 签到 · 新消息"),
        ("ios-clip", "iOS 剪藏 · 新消息"),
        ("unknown-agent", "unknown-agent · 新消息"),
        ("", "新消息"),
        ("   ", "新消息"),
        (None, "新消息"),
    ],
)
def test_build_body(source, expected):
    assert bark_notify._build_body(source) == expected


# ---------------------------------------------------------------------------
# 1b. 新增来源映射：线上库实际出现过的 source（2026-12-13 统计）逐个断言
# ---------------------------------------------------------------------------

NEW_SOURCE_LABELS = {
    "podcast-douyin": "抖音播客",
    "gemini": "Gemini 资讯",
    "gt-research": "GT 调研",
    "quark-monitor": "夸克监控",
    "qas": "QAS 日报",
    "workbuddy-checkin": "WorkBuddy 签到",
    "ios-clip": "iOS 剪藏",
}


@pytest.mark.parametrize("source,label", sorted(NEW_SOURCE_LABELS.items()))
def test_new_source_label_is_mapped(source, label):
    assert bark_notify.SOURCE_LABELS.get(source) == label
    assert bark_notify._build_body(source) == f"{label} · 新消息"


def test_source_labels_table_is_sane():
    labels = bark_notify.SOURCE_LABELS
    assert labels, "映射表不能为空"
    for source, label in labels.items():
        assert source and source == source.strip(), f"source 不能为空或带空白：{source!r}"
        assert label and label == label.strip(), f"label 不能为空或带空白：{source!r}"
        assert " · " not in label, f"label 里不要自带分隔符：{source!r}"
        assert len(label) <= 12, f"label 要短（≤12 字）：{source!r}"
        assert bark_notify._build_body(source) == f"{label} · 新消息"
    assert len(set(labels.values())) == len(labels), "不同 source 不应共用同一个中文名"


# ---------------------------------------------------------------------------
# 2. 静音开关：只有 extra.get("notify") is False 才跳过
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "extra,muted",
    [
        ({"notify": False}, True),
        ({"notify": True}, False),
        ({"notify": 0}, False),
        ({"notify": None}, False),
        ({}, False),
        (None, False),
        ("not-a-dict", False),
    ],
)
def test_is_muted(extra, muted):
    assert bark_notify._is_muted(extra) is muted


# ---------------------------------------------------------------------------
# 3. Bark 接口契约：载荷 / 8 秒超时 / 绝不带正文
# ---------------------------------------------------------------------------

def test_push_posts_expected_payload(monkeypatch, configured):
    captured: dict = {}

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["method"] = req.get_method()
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured["timeout"] = timeout
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResponse(200, b'{"code":200}')

    monkeypatch.setattr(bark_notify.urllib.request, "urlopen", fake_urlopen)
    bark_notify._push("油管播客 · 新消息")

    assert captured["url"] == "https://bark.example.com/push"
    assert captured["method"] == "POST"
    assert captured["headers"]["content-type"] == "application/json"
    assert captured["timeout"] == 8
    assert captured["body"] == {
        "device_key": "unit-test-device-key",
        "title": "AI 收件箱",
        "body": "油管播客 · 新消息",
        "group": "ai-inbox",
        "level": "active",
    }


def test_timeout_sec_is_eight():
    """超时锁定 8 秒：家庭网络 TLS 握手+RTT 抖动需要余量，防止被误改回去"""
    assert bark_notify.TIMEOUT_SEC == 8


# ---------------------------------------------------------------------------
# 4. 未配置：静默跳过，不外发、不报错、不打任何日志
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "url,key",
    [("", "k"), ("https://bark.example.com/push", ""), ("", ""), ("   ", "k")],
)
def test_unconfigured_is_silent(monkeypatch, log_capture, url, key):
    def boom(*args, **kwargs):
        raise AssertionError("未配置时绝不能外发请求")

    monkeypatch.setattr(bark_notify.urllib.request, "urlopen", boom)
    monkeypatch.setattr(settings, "BARK_PUSH_URL", url)
    monkeypatch.setattr(settings, "BARK_DEVICE_KEY", key)

    bark_notify._push("新消息")
    bark_notify._spawn("新消息")
    bark_notify.notify_new_message("podcast-youtube")
    bark_notify.notify_batch([("podcast-youtube", None)])

    assert log_capture.records == []


def test_whitespace_only_key_counts_as_unconfigured(monkeypatch, log_capture):
    monkeypatch.setattr(bark_notify.urllib.request, "urlopen", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(settings, "BARK_PUSH_URL", "https://bark.example.com/push")
    monkeypatch.setattr(settings, "BARK_DEVICE_KEY", "   ")
    bark_notify._push("新消息")
    assert log_capture.records == []


# ---------------------------------------------------------------------------
# 5. 异常只记一行 warning，绝不抛出、绝不泄露设备密钥
# ---------------------------------------------------------------------------

def test_http_error_warns_once_and_never_raises(monkeypatch, log_capture, configured):
    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, None)

    monkeypatch.setattr(bark_notify.urllib.request, "urlopen", fake_urlopen)
    bark_notify._push("新消息")
    assert len(log_capture.records) == 1
    assert log_capture.records[0].levelno == logging.WARNING
    assert "400" in log_capture.records[0].getMessage()


def test_timeout_warns_once_and_never_raises(monkeypatch, log_capture, configured):
    def fake_urlopen(req, timeout=None):
        raise TimeoutError("timed out")

    monkeypatch.setattr(bark_notify.urllib.request, "urlopen", fake_urlopen)
    bark_notify._push("新消息")
    assert len(log_capture.records) == 1
    assert log_capture.records[0].levelno == logging.WARNING


def test_non_200_status_warns_once(monkeypatch, log_capture, configured):
    monkeypatch.setattr(
        bark_notify.urllib.request, "urlopen", lambda req, timeout=None: _FakeResponse(500)
    )
    bark_notify._push("新消息")
    assert len(log_capture.records) == 1
    assert log_capture.records[0].levelno == logging.WARNING
    assert "500" in log_capture.records[0].getMessage()


def test_error_message_never_leaks_device_key(monkeypatch, log_capture):
    secret = "SUPER-SECRET-DEVICE-KEY"
    monkeypatch.setattr(settings, "BARK_PUSH_URL", "https://bark.example.com/push")
    monkeypatch.setattr(settings, "BARK_DEVICE_KEY", secret)

    def fake_urlopen(req, timeout=None):
        raise RuntimeError("boom " + secret + " " + "x" * 500)

    monkeypatch.setattr(bark_notify.urllib.request, "urlopen", fake_urlopen)
    bark_notify._push("新消息")

    text = log_capture.records[0].getMessage()
    assert secret not in text
    assert "***" in text
    assert len(text) <= 260


def test_spawn_uses_daemon_thread_and_returns_immediately(monkeypatch, configured):
    created: dict = {}

    class _FakeThread:
        def __init__(self, target=None, args=(), name=None, daemon=None, **kwargs):
            created.update(target=target, args=args, name=name, daemon=daemon)

        def start(self):
            created["started"] = True

    monkeypatch.setattr(bark_notify.threading, "Thread", _FakeThread)
    bark_notify._spawn("新消息")

    assert created["started"] is True
    assert created["daemon"] is True
    assert created["args"] == ("新消息",)
    assert created["target"] is bark_notify._push


def test_spawn_failure_never_raises(monkeypatch, log_capture, configured):
    class _BoomThread:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(bark_notify.threading, "Thread", _BoomThread)
    bark_notify._spawn("新消息")  # 不能抛
    assert len(log_capture.records) == 1
    assert log_capture.records[0].levelno == logging.WARNING


# ---------------------------------------------------------------------------
# 6. 接口钩子：只在入库成功后发，批量只发一条
# ---------------------------------------------------------------------------

def test_push_single_sends_after_insert(client):
    r = client.post(
        "/api/inbox",
        json={"title": "标题", "content": "正文", "source": "podcast-youtube"},
        headers=agent_headers(),
    )
    assert r.status_code == 201, r.text
    assert client.spawned == ["油管播客 · 新消息"]


def test_push_single_unknown_source_uses_raw_string(client):
    r = client.post(
        "/api/inbox",
        json={"title": "t", "content": "c", "source": "my-agent"},
        headers=agent_headers(),
    )
    assert r.status_code == 201
    assert client.spawned == ["my-agent · 新消息"]


def test_push_single_douyin_sends_friendly_label(client):
    r = client.post(
        "/api/inbox",
        json={"title": "t", "content": "c", "source": "podcast-douyin"},
        headers=agent_headers(),
    )
    assert r.status_code == 201
    assert client.spawned == ["抖音播客 · 新消息"]


def test_push_single_muted_sends_nothing(client):
    r = client.post(
        "/api/inbox",
        json={"title": "t", "content": "c", "source": "podcast-youtube", "extra": {"notify": False}},
        headers=agent_headers(),
    )
    assert r.status_code == 201
    assert client.spawned == []


def test_push_batch_sends_single_aggregate(client):
    r = client.post(
        "/api/inbox/batch",
        json={
            "messages": [
                {"title": "a", "source": "podcast-youtube"},
                {"title": "b", "source": "podcast-bilibili"},
                {"title": "c", "source": "memory-vector"},
            ]
        },
        headers=agent_headers(),
    )
    assert r.status_code == 201
    assert r.json()["count"] == 3
    assert client.spawned == ["3 条新消息"]


def test_push_batch_all_muted_sends_nothing(client):
    r = client.post(
        "/api/inbox/batch",
        json={
            "messages": [
                {"title": "a", "extra": {"notify": False}},
                {"title": "b", "extra": {"notify": False}},
            ]
        },
        headers=agent_headers(),
    )
    assert r.status_code == 201
    assert client.spawned == []


def test_push_batch_partially_muted_counts_only_unmuted(client):
    r = client.post(
        "/api/inbox/batch",
        json={
            "messages": [
                {"title": "a", "extra": {"notify": False}},
                {"title": "b", "source": "podcast-bilibili"},
                {"title": "c", "extra": {"notify": False}},
            ]
        },
        headers=agent_headers(),
    )
    assert r.status_code == 201
    assert client.spawned == ["1 条新消息"]


def test_failed_insert_sends_nothing(client):
    r = client.post(
        "/api/inbox",
        json={"title": "x", "is_starred": True, "is_knowledge": True},
        headers=agent_headers(),
    )
    assert r.status_code == 400
    assert client.spawned == []


def test_failed_batch_sends_nothing(client):
    r = client.post(
        "/api/inbox/batch",
        json={"messages": [{"title": "ok"}, {"title": "bad", "is_starred": True, "is_knowledge": True}]},
        headers=agent_headers(),
    )
    assert r.status_code == 400
    assert client.spawned == []
