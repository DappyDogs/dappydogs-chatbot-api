FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ ./src/
RUN python -m pip install --no-cache-dir .

USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "exec python -m uvicorn dappydogs_chatbot_api.api.runtime:create_service --factory --host 0.0.0.0 --port \"${PORT:-8000}\" --workers 1 --no-access-log"]
