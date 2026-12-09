FROM python:3.11-slim

WORKDIR /app

# 容器默认 UTC；显式指定时区，避免「凌晨 3 点」差 8 小时。
# 定时任务本身还会用 scheduler timezone="Asia/Shanghai" 显式指定，不依赖此处。
ENV TZ=Asia/Shanghai

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/

# 数据卷：数据库文件挂载到 /app/data
VOLUME ["/app/data"]

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
