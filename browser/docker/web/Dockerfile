FROM nginxinc/nginx-unprivileged:stable-alpine

COPY default.conf /etc/nginx/conf.d/default.conf
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/"]
CMD ["/bin/sh", "-ec", "if ! [ -f /srv/client/index.html ] || ! [ -r /srv/client/index.html ]; then echo 'Mount a browser export with a readable index.html at /srv/client' >&2; exit 1; fi; exec nginx -g 'daemon off;'"]
