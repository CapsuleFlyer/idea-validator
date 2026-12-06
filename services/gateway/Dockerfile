# Build context is the REPOSITORY ROOT (the shared library libs/common is copied in):
#   docker build -f services/gateway/Dockerfile -t idea-validator/gateway:$(git rev-parse --short HEAD) .
FROM python:3.12-slim AS build
WORKDIR /build
COPY libs/common /build/common
COPY services/gateway/requirements.txt .
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir /build/common -r requirements.txt

FROM python:3.12-slim
RUN useradd -m -u 1000 app
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY services/gateway/gateway ./gateway
COPY services/gateway/alembic ./alembic
COPY services/gateway/alembic.ini ./alembic.ini

USER 1000
EXPOSE 8000
CMD ["uvicorn", "gateway.main:app", "--host", "0.0.0.0", "--port", "8000"]
