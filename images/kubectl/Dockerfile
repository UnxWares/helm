# kubectl for the wait containers of openeverest-database-tools, built from its sources with a current Go toolchain:
# the official image (registry.k8s.io/kubectl) carries the golang.org/x/net and golang.org/x/text versions of the
# Kubernetes release, with known HIGH vulnerabilities, and is only rebuilt for the next Kubernetes patch release.
# The main package is cmd/kubectl of the Kubernetes release (checked against its SHA-256); the code it runs comes from
# the published Kubernetes modules of the same release (k8s.io/kubectl, client-go, component-base... v0.37.3), checked
# against go.sum, with the dependency versions of the release except the modules go.mod raises. Same build tags,
# static binary, path (/bin/kubectl) and entrypoint as the official image, on a distroless base, as uid 65532.
# VERSION is the Kubernetes release.
ARG VERSION=v1.37.3

FROM docker.io/library/golang:1.27-alpine3.24 AS build
ARG VERSION
# The commit of the release tag, and the SHA-256 of cmd/kubectl/kubectl.go at that commit.
ARG COMMIT=f81a9c5f95912fd97b7c8aa4966301aeae84a253
ARG MAIN_SHA256=b9660b8cacc734cf667f56fd55ae622e8f829536ac18aadf5fb1db0f8eb7edd5
ENV CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-mod=readonly
WORKDIR /src
COPY go.mod go.sum ./
RUN set -eux; \
    # The Kubernetes modules are versioned v0.<minor>.<patch> for the release v1.<minor>.<patch>.
    test "$(go list -m -f '{{.Version}}' k8s.io/kubectl)" = "v0.${VERSION#v1.}"; \
    go mod download; \
    go mod verify; \
    wget -q -O main.go "https://raw.githubusercontent.com/kubernetes/kubernetes/${COMMIT}/cmd/kubectl/kubectl.go"; \
    echo "${MAIN_SHA256}  main.go" | sha256sum -c -
# The version variables and build tags of the Kubernetes build (hack/lib/version.sh, hack/lib/golang.sh).
RUN set -eux; \
    minor=$(echo "$VERSION" | cut -d. -f2); \
    date=$(date -u +%Y-%m-%dT%H:%M:%SZ); \
    ldflags="-s -w"; \
    for pkg in k8s.io/client-go/pkg/version k8s.io/component-base/version; do \
        ldflags="$ldflags -X $pkg.gitVersion=${VERSION} -X $pkg.gitCommit=${COMMIT}"; \
        ldflags="$ldflags -X $pkg.gitMajor=1 -X $pkg.gitMinor=${minor} -X $pkg.buildDate=${date}"; \
    done; \
    go build -trimpath -tags selinux,notest,grpcnotrace -ldflags "$ldflags" -o /out/kubectl .; \
    go version -m /out/kubectl | grep -E '^/|golang.org/x/(net|text)|k8s.io/kubectl'; \
    /out/kubectl version --client; \
    /out/kubectl version --client -o json | grep -F "\"gitVersion\": \"${VERSION}\""; \
    /out/kubectl wait --help > /dev/null

FROM gcr.io/distroless/static-debian13:nonroot

ARG VERSION
LABEL org.opencontainers.image.title="kubectl" \
      org.opencontainers.image.description="kubectl built from the Kubernetes release sources with current Go modules, rebuilt weekly by UnxWares" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.vendor="UnxWares" \
      org.opencontainers.image.source="https://github.com/UnxWares/helm"

COPY --from=build /out/kubectl /bin/kubectl
# Any uid works: the charts set HOME to a writable directory (the openeverest-database-tools Jobs mount /tmp).
ENV HOME=/tmp
USER 65532:65532
ENTRYPOINT ["/bin/kubectl"]
