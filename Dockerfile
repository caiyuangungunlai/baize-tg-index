FROM python:3.12-slim
WORKDIR /app
COPY baize_tg_index.py .
VOLUME ["/data"]
ENV BAIZE_DB=/data/baize_tg_index.db
CMD ["python3", "baize_tg_index.py", "bot"]
