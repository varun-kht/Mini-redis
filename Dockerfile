FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MINI_REDIS_HOST=0.0.0.0

WORKDIR /app
COPY mini_redis.py .
COPY internal/ internal/

EXPOSE 6380
ENTRYPOINT ["python", "-m", "mini_redis"]
