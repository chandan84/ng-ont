FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY ngont ngont
COPY agents agents
RUN pip install --no-cache-dir -e ".[extract,tables,align,agents]"
COPY . .
RUN make schema
EXPOSE 8000
CMD ["uvicorn", "ngont.api:app", "--host", "0.0.0.0", "--port", "8000"]
