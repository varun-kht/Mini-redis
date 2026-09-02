FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MINI_REDIS_HOST=0.0.0.0

WORKDIR /app
COPY mini_redis.py .
COPY internal/ internal/
RUN mkdir /data && chown 10001:10001 /data
USER 10001:10001

EXPOSE 6380
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s CMD ["python", "-m", "internal.healthcheck"]
ENTRYPOINT ["python", "-m", "mini_redis"]
