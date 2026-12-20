# syntax=docker/dockerfile:1
FROM mcr.microsoft.com/dotnet/sdk:11.0 AS sdk
WORKDIR /source
COPY global.json Directory.Build.props ./
COPY src/VillageLife.Core/ src/VillageLife.Core/

FROM sdk AS browser-build
COPY src/VillageLife.Browser/ src/VillageLife.Browser/
RUN dotnet publish src/VillageLife.Browser -c Release --nologo -o /published \
    && cp -a /published/wwwroot /out \
    && chmod -R a+rX /out

FROM sdk AS save-build
COPY src/VillageLife.SaveHost/ src/VillageLife.SaveHost/
RUN dotnet publish src/VillageLife.SaveHost -c Release --nologo -o /out

FROM mcr.microsoft.com/dotnet/aspnet:11.0 AS saves
USER root
RUN install -d -m 0700 -o "$APP_UID" -g app /data/villages
WORKDIR /app
COPY --from=save-build /out/ ./
ENV ASPNETCORE_HTTP_PORTS=8080 VILLAGELIFE_SAVE_DIRECTORY=/data/villages
USER $APP_UID
EXPOSE 8080
ENTRYPOINT ["dotnet", "VillageLife.SaveHost.dll"]

FROM saves AS managed
USER root
RUN install -d -m 0700 -o "$APP_UID" -g app /app/data
COPY --from=browser-build /out/ /app/client/
ENV VILLAGELIFE_MANAGED=true VILLAGELIFE_BUNDLE=/app/client VILLAGELIFE_SAVE_DIRECTORY=/app/data BASE_URL=/
USER $APP_UID
HEALTHCHECK --interval=10s --timeout=4s --start-period=10s \
    CMD ["dotnet", "VillageLife.SaveHost.dll", "--check"]

FROM nginxinc/nginx-unprivileged:stable-alpine AS web
COPY docker/play/default.conf /etc/nginx/conf.d/default.conf
COPY --from=browser-build /out/ /srv/willowbank/
EXPOSE 8080
