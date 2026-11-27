FROM python:3.12-slim

WORKDIR /app

COPY shared/pyproject.toml shared/
COPY services/patch-validation/pyproject.toml services/patch-validation/

RUN pip install --no-cache-dir ./shared ./services/patch-validation

COPY shared/src shared/src
COPY services/patch-validation/src services/patch-validation/src

ENV PYTHONPATH=/app/shared/src:/app/services/patch-validation/src
EXPOSE 8003

CMD ["uvicorn", "patch_validation.main:app", "--host", "0.0.0.0", "--port", "8003"]
