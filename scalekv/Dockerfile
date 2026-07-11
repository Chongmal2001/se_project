FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY core ./core
COPY storage_service ./storage_service

ENV DATA_DIR=/data
EXPOSE 8000 9000

# One image, two roles, selected by the CMD the caller overrides:
#   gateway (stateless, default): app.main:app on 8000
#   storage (stateful):           storage_service.main:app on 9000
# One worker each: the gateway holds no state to share across workers, and the
# storage engine's in-memory map + AOF are single-owner by design (a second
# worker would just be a second, diverging copy of the shard). Scale out with
# more nodes, scale up with a bigger VM, or scale the two roles independently
# (see docker-compose.yml / infra/startup.sh).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
