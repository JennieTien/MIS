FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DX_DATA_DIR=/app/data \
    DX_DEV_MODE=0 \
    DX_SEED_DEMO=0

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY frontend ./frontend
RUN mkdir -p /app/data/uploads

EXPOSE 8000
# Render 等平台會用 PORT 指定連接埠；本機與 docker compose 沒設定時用 8000
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
