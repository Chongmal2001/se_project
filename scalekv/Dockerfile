FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY core ./core

ENV DATA_DIR=/data
EXPOSE 8000

# One worker per node: the store is a single in-process owner of its shard and
# log. Scale out with more nodes, scale up with a bigger VM.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
