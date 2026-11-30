# UnxWares images

Container images used by default by the charts of this repository, published on `ghcr.io/unxwares`. They are
rebuilt from the upstream sources on current Alpine bases, so they carry far fewer known vulnerabilities than
the upstream images, and they run as a non-root user with a read-only root filesystem. Each chart can still use
the upstream images instead (see its README).

| Image | Upstream | Changes from upstream |
|-------|----------|-----------------------|
| `postgres:17.12-alpine`, `postgres:18.7-alpine` | `docker.io/library/postgres` | Alpine packages upgraded, `su-exec` instead of `gosu` (built with an old Go toolchain) |
| `taiga-back:6.10.2` | `docker.io/taigaio/taiga-back` | Alpine, non-root (uid 999), dependencies bumped for known vulnerabilities, upstream security fixes not released yet (`patches/`), Django 3.2 security fixes backported by Debian (`django-patches/`), OIDC plugin built in |
| `taiga-front:6.10.3` | `docker.io/taigaio/taiga-front` | `docker.io/nginx/nginx-unprivileged` slim (latest nginx 1.30.x at each rebuild), non-root, port 8080, read-only root filesystem, OIDC plugin built in |
| `taiga-events:6.10.0` | `docker.io/taigaio/taiga-events` | Node.js 24, current dependencies, no npm, non-root, read-only root filesystem |
| `taiga-protected:6.10.1` | `docker.io/taigaio/taiga-protected` | Python 3.12 Alpine, current gunicorn and Werkzeug, non-root, read-only root filesystem |
| `pdns-auth:5.1.7` | `docker.io/powerdns/pdns-auth-51` | Alpine, built from the release tarball (checked against its SHA-256 and the OpenPGP signature of a PowerDNS release key) with the backends the chart uses (bind, gsqlite3, gpgsql, gmysql), no vim or curl |
| `pdns-recursor:5.4.9` | `docker.io/powerdns/pdns-recursor-54` | Alpine, built from the release tarball, checked against its SHA-256 and the OpenPGP signature of a PowerDNS release key |
| `postgresql-client:18` | `docker.io/library/postgres` (its `psql`) | The PostgreSQL client only, from Alpine packages, instead of a whole server image; latest 18.x at each rebuild, never older than `MIN_VERSION` (18.7) |
| `mysql-client:8.4` | `docker.io/library/mysql` (its `mysql`) | The MySQL client only, from the signed packages of the official MySQL repository on Oracle Linux 9 slim; latest 8.4.x at each rebuild, never older than `MIN_VERSION` (8.4.13) |
| `mongosh:2.14.3` | `docker.io/library/mongo` (its `mongosh`) | The official mongosh release, checked against its SHA-256, on a distroless base; its SBOM stays in the image so that scanners see the bundled dependencies |
| `kubectl:v1.37.3` | `registry.k8s.io/kubectl` | kubectl of the Kubernetes release (its `cmd/kubectl`, checked against its SHA-256, and the published `k8s.io/*` modules of the release), built with a current Go toolchain and the Go module updates of `go.mod` (`golang.org/x/net`, `golang.org/x/text`, OpenTelemetry) that the official image does not have yet; same build tags, static binary, path and entrypoint (`/bin/kubectl`), on distroless static, as uid 65532 |
| `cloudreve:4.19.1` | `docker.io/cloudreve/cloudreve` | Built from the release sources with the Go module updates (cloudreve/cloudreve#3618) and the security fixes of the master branch not released yet (among them WebDAV accounts scoped to a folder kept inside it, GHSA-w5fv-7x5q-g8qp), from `patches/`, current Alpine, same thumbnail tools (libvips, FFmpeg, LibreOffice, libheif, libraw); no aria2 or supervisord, no default time zone, non-root (uid 1000) |
| `fossflow:1.0.6` | `docker.io/abrar74774/fossflow` | Built from the upstream sources (commit `b06baad`, release v1.0.6) without the unused `uuid` dependency of the backend (`patches/`), current Alpine, no npm, su-exec or openssl; nginx on port 8080 and the backend run as uid 1000 with a read-only root filesystem, the backend listens on 127.0.0.1 only and its CORS headers (any origin) are dropped |
| `bind-exporter:0.8.0-67-g2a8cb35` | `docker.io/prometheuscommunity/bind-exporter` | Built from the sources of the master branch (commit `2a8cb35`, 67 commits after v0.8.0) with Go 1.27 and the `golang.org/x` module updates of `patches/` (prometheus-community/bind_exporter#301), static binary on distroless, same path, flags, port and user (`nobody`) |
| `bind9:9.20.31` | `docker.io/internetsystemsconsortium/bind9` | Built from the release tarball, checked against its SHA-256 and the OpenPGP signature of an ISC code-signing key, with the base (Alpine 3.24), build options, paths, ports and user (`bind`, uid 53) of the official image; rebuilt twice a week on current Alpine packages (the official image is rebuilt once per BIND release); starts as `bind` instead of root, logs to stderr, no procps, headers or static libraries |
| `bind-exporter:0.8.0-62-gbafd56f` | `docker.io/prometheuscommunity/bind-exporter` | Built from the sources of the master branch (commit `bafd56f`, 62 commits after v0.8.0) with Go 1.27 and the `golang.org/x` module updates of `patches/` (prometheus-community/bind_exporter#301), static binary on distroless, same path, flags, port and user (`nobody`) |
| `bind9:9.20.30` | `docker.io/internetsystemsconsortium/bind9` | Built from the release tarball, checked against its SHA-256 and the OpenPGP signature of an ISC code-signing key, with the base (Alpine 3.24), build options, paths, ports and user (`bind`, uid 53) of the official image; rebuilt twice a week on current Alpine packages (the official image is rebuilt once per BIND release); starts as `bind` instead of root, logs to stderr, no procps, headers or static libraries |
| `kener:4.2.2`, `kener:4.2.2-status` | `docker.io/rajnandan1/kener` (`-alpine` and `-status-alpine` tags) | Built from the release tarball with the steps of the upstream Dockerfile (Alpine variant, no documentation), for the root base path and, as `-status`, with `KENER_BASE_PATH=/status` (a matrix entry with `args` in `images.yaml`), with the lockfile of rajnandan1/kener#957 (`@sveltejs/kit` 2.70.4, `@sveltejs/adapter-node` 5.5.8, `fast-xml-parser` 5.12.1; `patches/`), current Alpine; no npm, npx, corepack or Yarn at runtime (their bundled dependencies carry the known vulnerabilities of the upstream image), application files owned by root, `ping` without its setuid bit; same paths, port, environment, entrypoint and user (`node`, uid 1000) |
| `excalidash-frontend:0.7.0` | `docker.io/zimengxiong/excalidash-frontend` | The web application built from the release tarball (checked against its SHA-256) as the official image builds it, served by Alpine's nginx with the nginx configuration template and the entrypoint of the release (same paths, `BACKEND_URL`, proxying of `/api/` and `/socket.io/`, headers); uid 101 as in the official image, port 8080 only; rebuilt twice a week on current Alpine packages (the official image is rebuilt once per ExcaliDash release, on nginx-unprivileged with the GeoIP, image filter, njs and XSLT modules, their libraries and curl, which this one leaves out) |

The images keep the upstream ports, paths, users and environment variables (PowerDNS: the same `pdns` user,
startup script and Jinja2 templates), except `taiga-front`, which listens on 8080 instead of 80, and `cloudreve`,
whose entrypoint is the binary itself (the upstream one starts aria2 under supervisord as root). `fossflow` listens on
8080 instead of 80, runs nginx and the backend as uid 1000 instead of starting as root, and refuses
`HTTP_AUTH_USER`/`HTTP_AUTH_PASSWORD` (the upstream entrypoint cannot hash them with OpenSSL 3). `bind9` runs
named as `bind` (uid 53) from the start instead of starting it as root with `-u bind`, and its default command is
`named -g` (logs to stderr) instead of `named -f` with a log file in `/var/log/bind`. The client images
(`postgresql-client`, `mysql-client`, `mongosh`) and `kubectl` run as uid 65532 with `HOME=/tmp`, for the Jobs of
`named -g` (logs to stderr) instead of `named -f` with a log file in `/var/log/bind`. `excalidash-frontend` only
listens on 8080 (the official image also listens on 80). The client images
(`postgresql-client`, `mysql-client`, `mongosh`) run as uid 65532 with `HOME=/tmp`, for the Jobs of
`openeverest-database-tools`.

## Tags and rebuilds

- `<version>`: the upstream version, rebuilt every Monday and Thursday on the current base image and Alpine packages. For
  `postgresql-client` and `mysql-client` it is a release series (`18`, `8.4`): each rebuild takes its latest client.
  The CVE watch (`.github/workflows/cve-watch.yaml`) also starts a rebuild when it finds a critical or high
  vulnerability that a rebuild fixes (OS package, Go standard library of the build image) and that the image's
  `.trivyignore` does not accept, at most once every 20 hours (see [SECURITY.md](../SECURITY.md)). Not for an OS
  package whose version the base image pins in `/etc/apk/world` (nginx in `taiga-front`): the watch says "bump the
  base" and names the base image.
- `<version>-<YYYYMMDD>`: one immutable tag per build, to pin a build.
- `<version>-amd64`, `<version>-arm64`: the per-architecture images behind the multi-arch tag.

`.github/workflows/images.yaml` builds every image natively on amd64 and arm64 and scans it with Trivy.
The images of `cloudreve`, `fossflow` and `openeverest-database-tools` (`kubectl` included) are also built by the
end-to-end tests (`.github/workflows/e2e.yaml`), which run the chart on them in kind and check what the application
does, so a change to one of these images is tested before it is published.
The `taiga-back`, `taiga-front`, `taiga-events`, `taiga-protected` and `postgres` (17) images are built by the `taiga`
end-to-end test in the same way, `bind9` and `bind-exporter` by the `bind9` one, `pdns-auth`, `pdns-recursor`,
`postgresql-client` and `mysql-client` by the `powerdns` one, and `kener` by the `kener` one.
`postgresql-client` and `mysql-client` by the `powerdns` one, and `excalidash-frontend` by the `excalidash` one.
Pull requests fail on a fixable CRITICAL or HIGH vulnerability, unless the image's `.trivyignore` says why it
is accepted (for `taiga-back`: the Django 3.2 vulnerabilities fixed by the Debian backports or not reachable in
Taiga, each one documented).
Taiga, each one documented; for `mongosh`: an FTP client it only uses for proxy auto-configuration files; for
`kener`: the SvelteKit vulnerabilities only fixed in SvelteKit 3, all in features Kener does not use).
The CVE watch shows the vulnerabilities these files list as accepted; the one of `cloudreve` is a medium one of its
captcha module, whose fixed versions no longer have the API Cloudreve calls, and whose vulnerable function the
version in use does not have.

## Signatures

Every published tag is signed with cosign, keyless, by the workflow:

```console
cosign verify ghcr.io/unxwares/taiga-back:6.10.2 \
  --certificate-identity 'https://github.com/UnxWares/helm/.github/workflows/images.yaml@refs/heads/main' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

## Sources and dependencies

- Upstream sources are downloaded from GitHub release tarballs and checked against the SHA-256 in each
  Dockerfile (`ARG *_SHA256`).
- `bind9` also checks the OpenPGP signature of the BIND tarball against the ISC code-signing keys of
  `bind9/isc-keyblock.asc` (from <https://www.isc.org/pgpkey/>); the build fails on a bad signature or on
  a key that is not in this file. Update the file when ISC publishes a new key.
- `pdns-auth` and `pdns-recursor` also check the OpenPGP signature of the PowerDNS tarball against the release
  keys of `pdns-auth/powerdns-keyblock.asc` and `pdns-recursor/powerdns-keyblock.asc` (the same file, from
  <https://powerdns.com/powerdns-keyblock.asc>, with the fingerprints listed in "Compiling PowerDNS" of the
  PowerDNS documentation); the build fails on a bad signature or on a key that is not in this file. Update both
  copies when PowerDNS publishes a new release key.
- `mongosh` checks the release archives against the SHA-256 in its Dockerfile, taken from archives verified with the
  Mongosh Release Signing Key (`ED58 1728 F2A4 69C9 4D18 BB58 CEED 0419 D361 CB16`). That key expires on
  2026-12-20; on 2026-11-30, <https://pgp.mongodb.com/mongosh.asc> still served it without a later expiry date. The
  next version bump fetches the key again from that URL, checks that it was extended or replaced (key ID against
  <https://www.mongodb.com/docs/mongodb-shell/install/verify-signatures/gpg/>), and verifies the new archives with it
  before taking their checksums.
- Python dependencies are pinned with hashes in `requirements.txt`, generated from `requirements.in` with
  `images/lock.sh <image directory>` (pip-compile in the image's own base).
- Security fixes merged upstream but not released yet are applied as `patches/*.patch`, taken as is from the
  upstream commits (the file name keeps the commit hash) and applied in order; the build fails if one stops
  applying. Drop them when the upstream release that contains them is out.
- `taiga-events` uses its own `package.json` and `package-lock.json` (current versions of the upstream
  dependencies); `npm audit` reports no vulnerability.
- `fossflow` builds with the upstream lockfile, which has the dependency updates UnxWares contributed upstream
  (Abrar74774/FossFLOW#24, in v1.0.6), and installs the backend dependencies from that lockfile.
  `patches/0001-backend-unused-uuid.patch` is ours, not an upstream commit: it removes `uuid` from the backend's
  `package.json` and lockfile entry, since the backend never imports it (the web app keeps it), so that its known
  vulnerability stays out of the image.
- `kubectl` pins its Go modules in `go.mod` and `go.sum`: the `k8s.io/*` modules of the Kubernetes release
  (`v0.37.3` for `v1.37.3`, the build checks that they match `VERSION`) with their dependency versions, except the
  block of modules raised for known vulnerabilities. To move to a new Kubernetes release: update `VERSION`, `COMMIT`
  (the commit of the tag) and `MAIN_SHA256` (of `cmd/kubectl/kubectl.go`) in the Dockerfile, then in
  `images/kubectl`: `go get k8s.io/kubectl@v0.X.Y k8s.io/client-go@v0.X.Y k8s.io/component-base@v0.X.Y`, keep only
  the raises still needed (`go list -m all` against the release's `go.mod`), and `go mod tidy`.
- `kener` builds with the upstream lockfile and `npm ci`, as its own Dockerfile does.
  `patches/0001-06eaaf0.patch` is the commit of our upstream pull request rajnandan1/kener#957, taken as is: in the
  lockfile only, it moves `@sveltejs/kit` and `@sveltejs/adapter-node` (both compiled into the server bundle) to
  2.70.4 and 5.5.8, and `fast-xml-parser` to 5.12.1 (with `is-unsafe` 2.0.3, `fast-xml-builder` 1.3.2 and
  `xml-naming` 0.3.1), releases within the ranges of `package.json` that fix known vulnerabilities; the build checks
  the three versions. Drop it when a Kener release has them. The `KENER_BASE_PATH` build argument (empty by default)
  is the base path compiled into the web application, as upstream; the build checks that the server bundle has it.
- `excalidash-frontend` builds the web application with the lockfile of the release (`npm ci`), like the official
  image; only the static files, the nginx configuration template and the entrypoint reach the image, without Node.js
  or `node_modules`. The build fails if the template no longer has the port 80 listener it removes.
- To move to a new upstream version: update `ARG VERSION` and the source checksums, regenerate the locks,
  build locally (`docker build images/<image>`), then bump the chart.
