"""认证：Agent API Key + 小程序访问 token"""
import hashlib
import hmac

from fastapi import Header, HTTPException, status

from .config import settings


def _make_token(password: str) -> str:
    """根据密码生成稳定 token（重启后不变）"""
    return hmac.new(
        settings.TOKEN_SECRET.encode(),
        password.encode(),
        hashlib.sha256,
    ).hexdigest()


def check_password(password: str) -> str | None:
    """校验访问密码，正确返回 token，否则返回 None"""
    if password == settings.ACCESS_PASSWORD:
        return _make_token(settings.ACCESS_PASSWORD)
    return None


def require_agent_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    """依赖：校验 Agent API Key"""
    if not x_api_key or x_api_key not in settings.AGENT_API_KEYS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key",
        )


def require_user_token(authorization: str | None = Header(default=None)) -> None:
    """依赖：校验小程序用户 token"""
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header",
        )
    parts = authorization.strip().split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Authorization format, expected 'Bearer <token>'",
        )
    expected = _make_token(settings.ACCESS_PASSWORD)
    if not hmac.compare_digest(parts[1], expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        )
