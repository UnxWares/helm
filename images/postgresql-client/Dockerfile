# PostgreSQL client (psql) for the openeverest-database-tools Jobs: Alpine with the PostgreSQL client package
# only, instead of a whole PostgreSQL server image. VERSION is the PostgreSQL major version: every weekly rebuild
# takes the latest minor release Alpine ships for it. The build fails below MIN_VERSION, the latest release when this
# file was last updated, so that a stale package mirror cannot publish an older client under the same tag.
ARG VERSION=18
FROM docker.io/library/alpine:3.24

ARG VERSION
ARG MIN_VERSION=18.7
RUN set -eux; \
    apk upgrade --no-cache; \
    apk add --no-cache "postgresql${VERSION}-client"; \
    psql --version | grep -F " ${VERSION}."; \
    version=$(psql --version | awk '{print $3}'); \
    if [ "$(apk version -t "$version" "$MIN_VERSION")" = "<" ]; then \
        echo "psql $version is older than $MIN_VERSION" >&2; exit 1; \
    fi

# Any uid works: HOME points to a writable directory, the charts mount an emptyDir on /tmp.
ENV HOME=/tmp
USER 65532:65532
