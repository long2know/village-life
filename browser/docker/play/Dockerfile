# syntax=docker/dockerfile:1
FROM mcr.microsoft.com/dotnet/sdk:10.0 AS sdk
WORKDIR /source
COPY global.json Directory.Build.props ./
COPY src/VillageLife.Core/ src/VillageLife.Core/

FROM sdk AS browser-build
RUN dotnet workload install wasm-tools --skip-manifest-update
COPY src/VillageLife.Browser/ src/VillageLife.Browser/
RUN dotnet publish src/VillageLife.Browser -c Release --nologo \
    && cp -a src/VillageLife.Browser/bin/Release/net10.0/browser-wasm/AppBundle /out \
    && chmod -R a+rX /out

FROM sdk AS save-build
COPY src/VillageLife.SaveHost/ src/VillageLife.SaveHost/
RUN dotnet publish src/VillageLife.SaveHost -c Release --nologo -o /out

FROM mcr.microsoft.com/dotnet/aspnet:10.0 AS saves
USER root
RUN install -d -m 0700 -o "$APP_UID" -g app /data/villages
WORKDIR /app
COPY --from=save-build /out/ ./
ENV ASPNETCORE_HTTP_PORTS=8080 VILLAGELIFE_SAVE_DIRECTORY=/data/villages
USER $APP_UID
EXPOSE 8080
ENTRYPOINT ["dotnet", "VillageLife.SaveHost.dll"]

FROM nginxinc/nginx-unprivileged:stable-alpine AS web
COPY docker/play/default.conf /etc/nginx/conf.d/default.conf
COPY --from=browser-build /out/ /srv/willowbank/
EXPOSE 8080
