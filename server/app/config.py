"""配置管理：从 .env 文件或环境变量读取"""
import os
from pathlib import Path
from dotenv import load_dotenv

# 加载 server/.env 文件
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Settings:
    """服务配置，所有值均可通过 .env 或环境变量覆盖"""

    # 服务监听
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8000"))

    # 数据库路径（相对于 server 目录，或绝对路径）
    _db_path = os.getenv("DB_PATH", "./data/inbox.db")
    DB_PATH: Path = Path(_db_path) if os.path.isabs(_db_path) else BASE_DIR / _db_path

    # Agent 推送用的 API Key，逗号分隔，支持多个
    AGENT_API_KEYS: set[str] = {
        k.strip() for k in os.getenv("AGENT_API_KEYS", "change-me-agent-key").split(",") if k.strip()
    }

    # 小程序访问密码
    ACCESS_PASSWORD: str = os.getenv("ACCESS_PASSWORD", "change-me-password")

    # token 轮换密钥（用于生成稳定的 token，重启后不变）
    TOKEN_SECRET: str = os.getenv("TOKEN_SECRET", "change-me-token-secret")

    # 单次推送消息最大数量
    MAX_BATCH_SIZE: int = int(os.getenv("MAX_BATCH_SIZE", "100"))

    # 单条消息分享短码的有效期（天）
    SHARE_TTL_DAYS: int = int(os.getenv("SHARE_TTL_DAYS", "7"))

    # 归档消息保留天数：归档满 N 天后（且开关开启时）物理删除
    ARCHIVE_RETENTION_DAYS: int = int(os.getenv("ARCHIVE_RETENTION_DAYS", "7"))

    # 自动清理定时任务：时区与执行时刻。
    # 容器默认 UTC，必须显式指定时区，否则「凌晨 3 点」会差 8 小时。
    SCHEDULER_TIMEZONE: str = os.getenv("SCHEDULER_TIMEZONE", "Asia/Shanghai")
    SCHEDULER_HOUR: int = int(os.getenv("SCHEDULER_HOUR", "3"))
    SCHEDULER_MINUTE: int = int(os.getenv("SCHEDULER_MINUTE", "0"))

    # --- 1.2.0 知识库同步（Obsidian）---------------------------------------
    # 消息移入知识库时，后端向同步服务（东京侧）POST 一条 Webhook。
    # 留空表示未配置：此时移入知识库不会外发请求，同步状态直接记为 failed。
    KB_SYNC_WEBHOOK_URL: str = os.getenv("KB_SYNC_WEBHOOK_URL", "").strip()
    # 同步服务鉴权用的 API Key（作为 X-API-Key 请求头发送）；留空则不带该头。
    # 任何日志都不得打印该值。
    KB_SYNC_API_KEY: str = os.getenv("KB_SYNC_API_KEY", "").strip()
    # Webhook 请求超时（秒）
    KB_SYNC_TIMEOUT_SEC: float = float(os.getenv("KB_SYNC_TIMEOUT_SEC", "15"))
    # Obsidian Vault 名称的默认值（可在小程序设置页覆盖，持久化在 settings 表）
    DEFAULT_OBSIDIAN_VAULT: str = os.getenv("DEFAULT_OBSIDIAN_VAULT", "知识库").strip() or "知识库"

    # --- Bark iOS 系统提醒（可选）-------------------------------------------
    # 消息入库成功后异步推一条 Bark 通知：只有「来源 · 新消息」，不含标题与正文。
    BARK_PUSH_URL: str = os.getenv("BARK_PUSH_URL", "https://bark.50783352.xyz/push").strip()
    # Bark 设备密钥；留空 = 不发提醒。**任何日志都不得打印该值。**
    BARK_DEVICE_KEY: str = os.getenv("BARK_DEVICE_KEY", "").strip()


settings = Settings()

# 确保数据库目录存在
settings.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
