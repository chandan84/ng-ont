FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git make && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md LICENSE ./
COPY ngont ngont
COPY agents agents
ARG EXTRAS=extract,tables,align,agents
RUN pip install --no-cache-dir -e ".[${EXTRAS}]"
COPY . .
RUN make schema
EXPOSE 8000
CMD ["uvicorn", "ngont.api:app", "--host", "0.0.0.0", "--port", "8000"]
