"""统一日志：保证容器日志（docker logs）里能看到迁移、定时任务与设置变更。

uvicorn 只配置自己的 logger，业务 logger 默认不会输出到标准输出，
所以这里给 `ai_inbox` 这棵 logger 树挂一个 stdout handler。
"""
import logging
import sys

ROOT_NAME = "ai_inbox"
_FORMAT = "[%(asctime)s] %(levelname)s %(name)s: %(message)s"


def get_logger(name: str = ROOT_NAME) -> logging.Logger:
    """获取业务 logger（自动挂载 handler，重复调用不会重复输出）"""
    root = logging.getLogger(ROOT_NAME)
    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        # 不再向 root 传播，避免与 uvicorn 的日志重复输出
        root.propagate = False
    full_name = name if name == ROOT_NAME or name.startswith(ROOT_NAME + ".") else f"{ROOT_NAME}.{name}"
    return logging.getLogger(full_name)
