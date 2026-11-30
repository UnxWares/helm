# ExcaliDash frontend built from the release sources: the static web application, served by Alpine's nginx as uid
# 101 with the nginx configuration template and the entrypoint of the release (same paths, same proxying of /api/ and
# /socket.io/ to BACKEND_URL, same security headers), on port 8080 only. The official image
# (zimengxiong/excalidash-frontend) runs nginx.org's nginx on nginx-unprivileged, whose base is only refreshed at each
# ExcaliDash release; this one is rebuilt twice a week on the current Alpine packages, without the unused nginx
# modules (GeoIP, image filter, njs, XSLT) and their libraries, nor curl.
ARG VERSION=0.7.0

FROM docker.io/library/node:24-alpine3.24 AS build
ARG VERSION
ARG EXCALIDASH_SHA256=f29e3dfb6696b44c1e1822ca09238a83dfe75688ac458444d95a612c5e86237c
WORKDIR /src
RUN set -eux; \
    wget -q -O /tmp/excalidash.tar.gz "https://github.com/ZimengXiong/ExcaliDash/archive/refs/tags/v${VERSION}.tar.gz"; \
    echo "${EXCALIDASH_SHA256}  /tmp/excalidash.tar.gz" | sha256sum -c -; \
    tar -xzf /tmp/excalidash.tar.gz --strip-components=1; \
    test "$(cat VERSION)" = "$VERSION"
WORKDIR /src/frontend
# The release tag as build label, as in the official image (shown in the settings).
ENV VITE_APP_BUILD_LABEL=${VERSION} \
    NODE_OPTIONS=--max-old-space-size=4096
RUN set -eux; \
    npm ci --no-audit --no-fund; \
    npm run build; \
    grep -q 'id="root"' dist/index.html
# The nginx configuration of the release without its port 80 listener: binding a port under 1024 needs root or the
# net.ipv4.ip_unprivileged_port_start sysctl, and the chart sends its traffic to 8080. The build fails if the template
# no longer has these lines.
RUN set -eux; \
    grep -Eq '^ +listen 80;$' nginx.conf.template; \
    grep -Eq '^ +listen 8080;$' nginx.conf.template; \
    sed -i -E '/^ +listen 80;$/d' nginx.conf.template; \
    if grep -Eq 'listen +80;' nginx.conf.template; then exit 1; fi; \
    chmod 0444 nginx.conf.template; \
    chmod 0555 docker-entrypoint.sh

FROM docker.io/library/alpine:3.24

ARG VERSION
LABEL org.opencontainers.image.title="excalidash-frontend" \
      org.opencontainers.image.description="ExcaliDash frontend (web application and nginx proxy) on Alpine, non-root, rebuilt twice a week by UnxWares" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.licenses="LGPL-3.0-only" \
      org.opencontainers.image.vendor="UnxWares" \
      org.opencontainers.image.source="https://github.com/UnxWares/helm"

# The nginx user and group get uid and gid 101, as in the official nginx images (the chart runs the pod as 101),
# before the package creates them with the next free ids. Logs go to the container output, as in the official image:
# the release configuration keeps the default log paths (logs/ under the /var/lib/nginx prefix, a link to
# /var/log/nginx), reachable by any uid.
RUN set -eux; \
    apk upgrade --no-cache; \
    addgroup -S -g 101 nginx; \
    adduser -S -D -H -u 101 -h /var/lib/nginx -s /sbin/nologin -G nginx -g nginx nginx; \
    apk add --no-cache nginx; \
    test "$(id -u nginx):$(id -g nginx)" = 101:101; \
    ln -sf /dev/stdout /var/log/nginx/access.log; \
    ln -sf /dev/stderr /var/log/nginx/error.log; \
    chmod 0755 /var/lib/nginx /var/log/nginx; \
    nginx -v

COPY --from=build /src/frontend/dist /usr/share/nginx/html
COPY --from=build /src/frontend/nginx.conf.template /etc/nginx/nginx.conf.template
COPY --from=build /src/frontend/docker-entrypoint.sh /docker-entrypoint.sh

# The entrypoint writes /tmp/nginx.conf from the template (BACKEND_URL, default backend:8000), checks it, then starts
# nginx with it: pid and temporary files in /tmp, the only writes.
USER 101:101
EXPOSE 8080
STOPSIGNAL SIGQUIT
ENTRYPOINT ["/docker-entrypoint.sh"]
CMD ["nginx", "-c", "/tmp/nginx.conf", "-g", "daemon off;"]
