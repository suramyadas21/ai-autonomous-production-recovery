FROM python:3.12-slim

WORKDIR /app

COPY shared/pyproject.toml shared/
COPY services/core-api/pyproject.toml services/core-api/

RUN pip install --no-cache-dir ./shared ./services/core-api

COPY shared/src shared/src
COPY services/core-api/src services/core-api/src

ENV PYTHONPATH=/app/shared/src:/app/services/core-api/src
EXPOSE 8000

CMD ["uvicorn", "core_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
