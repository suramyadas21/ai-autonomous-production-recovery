FROM python:3.12-slim

WORKDIR /app

COPY shared/pyproject.toml shared/
COPY services/recovery-orchestrator/pyproject.toml services/recovery-orchestrator/

RUN pip install --no-cache-dir ./shared ./services/recovery-orchestrator

COPY shared/src shared/src
COPY services/recovery-orchestrator/src services/recovery-orchestrator/src

ENV PYTHONPATH=/app/shared/src:/app/services/recovery-orchestrator/src
EXPOSE 8001

CMD ["uvicorn", "recovery_orchestrator.main:app", "--host", "0.0.0.0", "--port", "8001"]
