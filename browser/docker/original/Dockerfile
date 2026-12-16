# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm AS upstream-build
WORKDIR /build
COPY --from=upstream /pyproject.toml ./
COPY --from=upstream /src/ ./src/
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --no-deps .

FROM python:3.12-slim-bookworm AS server
WORKDIR /app
COPY --from=upstream-build /opt/venv /opt/venv
COPY src/original_browser/*.py ./original_browser/
ENV PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
ENTRYPOINT ["python", "-m", "original_browser"]
CMD ["serve", "--assets", "/assets", "--state", "/state", "--api-only"]

FROM mcr.microsoft.com/dotnet/sdk:10.0 AS client-build
WORKDIR /source
COPY global.json Directory.Build.props ./
RUN dotnet workload install wasm-tools --skip-manifest-update
COPY src/VillageLife.Client/ src/VillageLife.Client/
RUN dotnet publish src/VillageLife.Client -c Release --nologo \
    && chmod -R a+rX src/original_browser/wwwroot/dotnet

FROM nginxinc/nginx-unprivileged:stable-alpine AS web
COPY docker/original/default.conf /etc/nginx/conf.d/default.conf
COPY src/original_browser/wwwroot/ /srv/original/
COPY --from=client-build /source/src/original_browser/wwwroot/dotnet/client.js /srv/original/dotnet/
COPY --from=client-build /source/src/original_browser/wwwroot/dotnet/_framework/ /srv/original/dotnet/_framework/
EXPOSE 8080
