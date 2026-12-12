#!/usr/bin/env bash
set -euo pipefail

container=$1
port=$2
network=$3

docker build -t "$container" .
docker run -d --name "$container" --network "$network" \
  -p "127.0.0.1:$port:$port" -e "PORT=$port" \
  -e DATABASE_URL=postgresql+asyncpg://cal:cal@postgres:5432/cal \
  -e RUN_MIGRATIONS=true -e SEED_ON_START=true "$container"
for attempt in {1..30}; do
  if curl -fsS "http://127.0.0.1:$port/health"; then
    exit 0
  fi
  sleep 2
done
docker logs "$container"
exit 1
