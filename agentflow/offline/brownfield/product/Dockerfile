FROM python:3.12-slim
WORKDIR /srv
COPY app ./app
COPY migrations ./migrations
ENV HOST=0.0.0.0 PORT=8000 DATABASE_PATH=/data/shortener.db ANALYTICS_PATH=/data/analytics.db \
    DATABASE_SHARDS=4 ASYNC_CLICKS=1 READ_REPLICAS=1
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "app"]
