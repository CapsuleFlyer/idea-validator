FROM python:3.12-slim
RUN useradd -m -u 1000 app && pip install --no-cache-dir httpx==0.28.1
WORKDIR /app
COPY jobs/evaluation/run_eval.py jobs/evaluation/evalmetrics.py ./
COPY eval/ ./eval/
USER 1000
ENTRYPOINT ["python", "run_eval.py"]
