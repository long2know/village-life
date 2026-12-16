FROM nginxinc/nginx-unprivileged:stable-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03
USER root
RUN apk add --no-cache python3 ca-certificates \
    && mkdir -p /app/data /run/private \
    && chmod 1777 /app/data
WORKDIR /opt/browser
COPY prepare.py serve.py default.conf landscape.css landscape.js provision.js taps.js ./
USER 101:101
ENV BASE_URL=/
VOLUME /app/data
EXPOSE 8080
HEALTHCHECK --start-period=15m --interval=10s --timeout=3s --retries=3 \
    CMD wget -q -O /dev/null "http://127.0.0.1:8080${BASE_URL%/}/healthz"
ENTRYPOINT ["python3", "-B", "/opt/browser/serve.py"]
CMD ["--container"]
