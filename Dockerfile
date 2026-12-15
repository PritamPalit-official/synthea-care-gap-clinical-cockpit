FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY api.py pyproject.toml ./
COPY ehrmart/ ./ehrmart/
COPY sql/ ./sql/
COPY assets/ ./assets/
COPY data/export/patient_cohort_summary.csv ./data/export/patient_cohort_summary.csv
COPY data/export/payer_condition_lod_benchmarks.csv ./data/export/payer_condition_lod_benchmarks.csv

RUN useradd --create-home --shell /bin/bash appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
