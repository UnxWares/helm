# Kener built from the release sources with the steps of its own Dockerfile for the Alpine variant (without the
# documentation), plus the lockfile updates of patches/, on a current Alpine. Same layout (/app), port (3000),
# environment, entrypoint and user (node, uid 1000) as rajnandan1/kener:<version>-alpine. The differences:
# npm, npx, corepack and Yarn are left out of the runtime (their bundled dependencies carry most of the known
# vulnerabilities of the upstream image), the application files belong to root (uid 1000 can only write to
# /app/database), the Alpine packages are upgraded at each rebuild, and only the ping tool of iputils is installed,
# with its cap_net_raw file capability but without the setuid bit.
#
# The base path is compiled into the web application, as upstream: the KENER_BASE_PATH build argument, empty (root of
# the origin) by default. images.yaml also builds it with KENER_BASE_PATH=/status, published as <version>-status like
# rajnandan1/kener:<version>-status-alpine.
ARG VERSION=4.2.2
ARG KENER_BASE_PATH=

FROM docker.io/library/node:24-alpine3.24 AS build
ARG VERSION
ARG KENER_SHA256=6d2086fc6ae5800f4185847c15e6849c71f1bb5fae54389091b9c4bcf8b49ff5
ENV NPM_CONFIG_LOGLEVEL=error
WORKDIR /app
COPY patches/ /patches/
RUN set -eux; \
    apk add --no-cache build-base python3 sqlite sqlite-dev tzdata patch; \
    wget -q -O /tmp/kener.tar.gz "https://github.com/rajnandan1/kener/archive/refs/tags/v${VERSION}.tar.gz"; \
    echo "${KENER_SHA256}  /tmp/kener.tar.gz" | sha256sum -c -; \
    tar -xzf /tmp/kener.tar.gz --strip-components=1; \
    for p in /patches/*.patch; do patch -p1 --forward < "$p"; done
# As upstream: every dependency from the lockfile (the native modules for this platform). The base path does not
# change this layer, so the builds for several base paths share it.
RUN npm ci --no-fund --no-audit
# The build without the documentation routes, then the production dependencies only. The checks stop the build if
# the base path is malformed or missing from the server bundle, or if the version or the patched dependencies are not
# the expected ones (@sveltejs/adapter-node is a build dependency compiled into build/, checked before the prune).
ARG KENER_BASE_PATH
ENV KENER_BASE_PATH=${KENER_BASE_PATH}
RUN set -eux; \
    printf '%s\n' "$KENER_BASE_PATH" | grep -Eqx '(/[A-Za-z0-9._~-]+)*'; \
    rm -rf "src/routes/(docs)" .svelte-kit; \
    npm run build; \
    grep -rqF "appPath: \"${KENER_BASE_PATH#/}${KENER_BASE_PATH:+/}_app\"" build/server; \
    test "$(node -p 'require("./node_modules/@sveltejs/adapter-node/package.json").version')" = 5.5.8; \
    npm prune --omit=dev --no-fund --no-audit; \
    test "$(node -p 'require("./package.json").version')" = "$VERSION"; \
    test "$(node -p 'require("./node_modules/@sveltejs/kit/package.json").version')" = 2.70.4; \
    test "$(node -p 'require("./node_modules/fast-xml-parser/package.json").version')" = 5.12.1; \
    test -f build/main.js; \
    chmod 0755 docker-entrypoint.sh

FROM docker.io/library/node:24-alpine3.24

ARG VERSION
ARG KENER_BASE_PATH
LABEL org.opencontainers.image.title="kener" \
      org.opencontainers.image.description="Kener status page on Alpine, without npm, rebuilt twice a week by UnxWares" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.vendor="UnxWares" \
      org.opencontainers.image.source="https://github.com/UnxWares/helm"

# The runtime tools of the upstream image: the sqlite3 client (backups), time zones, ping and ping6 (ICMP monitors)
# and curl (health check, helm test pod). setcap is only installed for the build of this layer. npm, npx, corepack
# and Yarn are not needed at runtime.
RUN set -eux; \
    apk upgrade --no-cache; \
    apk add --no-cache sqlite tzdata iputils-ping curl; \
    apk add --no-cache --virtual .setcap libcap-setcap; \
    chmod u-s /bin/ping; \
    setcap cap_net_raw+ep /bin/ping; \
    apk del --no-cache .setcap; \
    rm -rf /usr/local/lib/node_modules /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \
           /usr/local/bin/yarn /usr/local/bin/yarnpkg /opt/yarn-*; \
    mkdir -p /app/database; \
    chown node:node /app/database

# KENER_BASE_PATH: the base path compiled into build/, as in the upstream image.
ENV NODE_ENV=production \
    PORT=3000 \
    KENER_BASE_PATH=${KENER_BASE_PATH} \
    BODY_SIZE_LIMIT=3M \
    TZ=UTC \
    NODE_OPTIONS="--experimental-strip-types"

WORKDIR /app
# What the upstream image copies, in the same places: production dependencies, manifest, migrations and seeds with
# the files they import at runtime, locales, the build output and the entrypoint.
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/package.json ./package.json
COPY --from=build /app/migrations ./migrations
COPY --from=build /app/seeds ./seeds
COPY --from=build /app/src/lib/server/db/seedSiteData.ts ./src/lib/server/db/seedSiteData.ts
COPY --from=build /app/src/lib/server/db/seedMonitorData.ts ./src/lib/server/db/seedMonitorData.ts
COPY --from=build /app/src/lib/server/db/seedPagesData.ts ./src/lib/server/db/seedPagesData.ts
COPY --from=build /app/src/lib/allPerms.ts ./src/lib/allPerms.ts
COPY --from=build /app/src/lib/server/templates/general ./src/lib/server/templates/general
COPY --from=build /app/src/lib/locales ./src/lib/locales
COPY --from=build /app/build ./build
COPY --from=build /app/docker-entrypoint.sh ./docker-entrypoint.sh

USER 1000:1000
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD sh -c 'curl -sf http://localhost:${PORT}${KENER_BASE_PATH}/healthcheck || exit 1'
ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["node", "build/main.js"]
