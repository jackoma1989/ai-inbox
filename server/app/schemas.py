"""Pydantic 数据模型：请求校验与响应序列化"""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class MessageCreate(BaseModel):
    """单条消息推送请求"""
    title: str = Field(default="", max_length=500, description="标题")
    content: str = Field(default="", description="正文，支持 Markdown/纯文本")
    source: str = Field(default="agent", max_length=100, description="来源标识，如 news-agent")
    url: str = Field(default="", max_length=2000, description="原文链接")
    tags: list[str] = Field(default_factory=list, description="标签列表")
    extra: dict[str, Any] = Field(default_factory=dict, description="任意结构化元数据")
    created_at: str | None = Field(default=None, description="可选：指定创建时间 ISO8601，缺省用服务器时间")
    is_read: bool = Field(default=False, description="可选：初始已读状态，默认 false")
    is_starred: bool = Field(default=False, description="可选：初始收藏状态，默认 false")
    is_knowledge: bool = Field(default=False, description="可选：初始知识库状态，与 is_starred 互斥")


class BatchCreate(BaseModel):
    """批量推送请求"""
    messages: list[MessageCreate] = Field(..., min_length=1, description="消息列表")


class MessageUpdate(BaseModel):
    """消息更新请求，所有字段可选"""
    title: str | None = Field(default=None, max_length=500)
    content: str | None = None
    source: str | None = Field(default=None, max_length=100)
    url: str | None = Field(default=None, max_length=2000)
    tags: list[str] | None = None
    extra: dict[str, Any] | None = None
    is_read: bool | None = None
    is_starred: bool | None = None
    is_knowledge: bool | None = None


class TagOp(BaseModel):
    """添加/移除标签"""
    tag: str = Field(..., min_length=1, max_length=50)


class MessageOut(BaseModel):
    """消息输出模型"""
    id: int
    title: str
    content: str
    source: str
    url: str
    tags: list[str]
    extra: dict[str, Any]
    is_read: bool
    is_starred: bool
    is_knowledge: bool = False
    archived_at: str | None = None
    kb_sync_status: str | None = None
    kb_vault: str | None = None
    kb_file_path: str | None = None
    kb_synced_at: str | None = None
    kb_sync_error: str | None = None
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class KbSyncCallback(BaseModel):
    """知识库同步服务回调写回同步状态（需 X-API-Key）"""
    kb_sync_status: Literal["pending", "synced", "failed"]
    kb_vault: str | None = Field(default=None, max_length=64)
    kb_file_path: str | None = Field(default=None, max_length=500)
    kb_synced_at: str | None = Field(default=None, max_length=64)
    kb_sync_error: str | None = Field(default=None, max_length=500)


class SettingsOut(BaseModel):
    """服务端设置（持久化在数据库，换设备 / 重装小程序保持一致）"""
    auto_delete_archived: bool = Field(
        default=False, description="是否自动删除归档满 N 天的消息（默认关）"
    )
    archive_retention_days: int = Field(
        default=7, description="归档消息自动清理保留天数（由服务端 ARCHIVE_RETENTION_DAYS 控制）"
    )
    obsidian_vault_name: str = Field(default="知识库", description="Obsidian 知识库 Vault 名称")


class SettingsUpdate(BaseModel):
    """设置更新，所有字段可选；未传的字段保持不变"""
    auto_delete_archived: bool | None = None
    obsidian_vault_name: str | None = None


class MessageListOut(BaseModel):
    """分页列表输出"""
    total: int
    page: int
    page_size: int
    items: list[MessageOut]


class AuthRequest(BaseModel):
    """访问密码验证请求"""
    password: str


class AuthResponse(BaseModel):
    """token 响应"""
    token: str
    message: str = "ok"


class ShareCreate(BaseModel):
    """创建单条消息分享"""
    message_id: int = Field(..., ge=1, description="要分享的消息 ID")


class ShareOut(BaseModel):
    """分享短码与落地页路径"""
    code: str
    path: str
    expires_at: str
    ttl_days: int


class SharedMessageOut(BaseModel):
    """凭短码只读返回的消息内容（不含 extra / 已读 / 收藏等私有状态）"""
    title: str
    content: str
    source: str
    url: str
    tags: list[str]
    created_at: str


class StatsOut(BaseModel):
    """统计信息"""
    total: int
    unread: int
    starred: int
    knowledge: int = 0
    sources: dict[str, int]
    top_tags: list[dict[str, Any]]
