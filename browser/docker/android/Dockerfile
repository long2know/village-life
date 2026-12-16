FROM nginxinc/nginx-unprivileged:stable-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03
USER root
RUN apk add --no-cache python3 ca-certificates \
    && mkdir -p /var/cache/wasmdroid /run/private \
    && chmod 1777 /var/cache/wasmdroid
WORKDIR /opt/browser
COPY prepare.py serve.py default.conf landscape.css landscape.js provision.js taps.js ./
USER 101:101
VOLUME /var/cache/wasmdroid
EXPOSE 8080
ENTRYPOINT ["python3", "-B", "/opt/browser/serve.py"]
CMD ["--container"]
