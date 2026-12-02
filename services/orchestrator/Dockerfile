# Build context is the REPOSITORY ROOT (the shared library libs/common is copied in):
#   docker build -f services/orchestrator/Dockerfile -t idea-validator/orchestrator:$(git rev-parse --short HEAD) .
FROM python:3.12-slim AS build
WORKDIR /build
COPY libs/common /build/common
COPY services/orchestrator/requirements.txt .
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir /build/common -r requirements.txt

FROM python:3.12-slim
RUN useradd -m -u 1000 app
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY services/orchestrator/orchestrator ./orchestrator

USER 1000
EXPOSE 8000
CMD ["uvicorn", "orchestrator.main:app", "--host", "0.0.0.0", "--port", "8000"]
