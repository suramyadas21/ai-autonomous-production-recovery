FROM python:3.12-slim

WORKDIR /app

COPY shared/pyproject.toml shared/
COPY services/ai-investigation/pyproject.toml services/ai-investigation/

RUN pip install --no-cache-dir ./shared ./services/ai-investigation

COPY shared/src shared/src
COPY services/ai-investigation/src services/ai-investigation/src

ENV PYTHONPATH=/app/shared/src:/app/services/ai-investigation/src
EXPOSE 8002

CMD ["uvicorn", "ai_investigation.main:app", "--host", "0.0.0.0", "--port", "8002"]
