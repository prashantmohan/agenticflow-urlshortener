FROM python:3.12-slim
WORKDIR /srv
COPY app ./app
ENV HOST=0.0.0.0 PORT=8000 DATABASE_PATH=/data/shortener.db
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "app"]
