# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm AS build

WORKDIR /build
COPY --from=upstream /pyproject.toml ./
COPY --from=upstream /src/ ./src/
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --no-deps .

FROM python:3.12-slim-bookworm

RUN install -d -m 0700 -o 10001 -g 10001 /data/saves
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    HOME=/data/saves \
    VILLAGELIFE_DB=/data/saves/worlds.sqlite3 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 10001:10001

HEALTHCHECK --interval=5s --timeout=3s --start-period=10s \
    CMD ["python", "-c", "import json, sys, urllib.request; response = urllib.request.urlopen('http://127.0.0.1:8765/health', timeout=2); sys.exit(json.load(response)['service'] != 'villagelife-revival-server')"]
ENTRYPOINT ["python", "-m", "villagelife"]
CMD ["serve", "--port", "8765"]
