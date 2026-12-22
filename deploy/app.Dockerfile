FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md LICENSE ./
COPY ngont ngont
COPY agents agents
RUN pip install --no-cache-dir ".[control,gcp,databases]"
COPY schema schema
COPY prompts prompts
COPY queries queries
COPY mappings mappings
RUN gen-shacl schema/sop.yaml > schema/sop.shacl.ttl && useradd --system app
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1 NGONT_BUNDLED_MAPPINGS=0
USER app
CMD ["sh", "-c", "exec uvicorn ngont.control.app:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips '*'"]
