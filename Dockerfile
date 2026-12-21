FROM python:3.12-slim
WORKDIR /app
COPY baize_tg_index.py .
RUN useradd -r -u 10001 baize && mkdir -p /data && chown baize /data
USER baize
VOLUME ["/data"]
ENV BAIZE_DB=/data/baize_tg_index.db HOST=127.0.0.1
CMD ["python3", "baize_tg_index.py", "bot"]
