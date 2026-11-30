# Taiga Helm Chart

![Version: 2026.11.9](https://img.shields.io/badge/Version-2026.11.9-informational?style=flat-square) ![Type: application](https://img.shields.io/badge/Type-application-informational?style=flat-square) ![AppVersion: 6.10.2](https://img.shields.io/badge/AppVersion-6.10.2-informational?style=flat-square)
[![UWOSC: maintained](https://helm.unxwares.studio/assets/uwosc/mini-maintained.svg)](https://helm.unxwares.studio/#open-source)

[Taiga](https://taiga.io/) is an open-source project management platform for agile teams (Scrum, Kanban, issues,
wiki). This chart deploys the whole stack of [taiga-docker](https://github.com/taigaio/taiga-docker): backend API,
Celery workers, events (websockets), front, protected media, an nginx gateway, two RabbitMQ brokers and, optionally,
a bundled PostgreSQL. It is maintained by [UnxWares](https://github.com/UnxWares) in the
[UnxWares/helm](https://github.com/UnxWares/helm) repository; it is not an official Taiga chart.

## Features

- **Taiga 6.10 on UnxWares images by default**: rebuilt twice a week from the upstream sources on current Alpine
  bases, with the upstream security fixes not released yet, OIDC plugin built in; the official images stay available
  with `global.imageProvider: upstream` (see [Images](#images))
- **Generated secrets** (Django key, database and broker passwords) kept across upgrades, or your own Secrets;
  passwords reach containers through `secretKeyRef` only, broker URLs are assembled with Kubernetes `$(VAR)` expansion
- **Supported versions**: PostgreSQL 17 (18 opt-in), RabbitMQ 4.4, nginx 1.30 (the chart shipped PostgreSQL 12.3,
  RabbitMQ 3.8 and nginx 1.19, all end-of-life, before 2026.10.1)
- **Hardened**: with the UnxWares images every pod runs as non-root with a read-only root filesystem and no
  capability; seccomp `RuntimeDefault`, no service account token; optional NetworkPolicies that leave the gateway as
  the only entry point
- **Periodic tasks sent once**: the Celery beat scheduler runs in its own single pod, so the workers can be scaled
- **Media that works out of the box**: backend, async workers and gateway share one volume. With a ReadWriteOnce
  volume the chart schedules them on the same node; use ReadWriteMany to spread them
- Ingress or Gateway API HTTPRoute (websockets included)
- External PostgreSQL or a bundled single-pod PostgreSQL, existing Secrets and existing claims for every volume
- Single sign-on with OpenID Connect (`global.oidc`), SMTP email, horizontal pod autoscalers for the backend, the
  workers and the front
- `helm test` checks the API, the front, the events websocket and the attachment protection without changing anything

## Architecture

Names below assume a release called `taiga` (resources are named `<release>-<component>`, or
`<release>-taiga-<component>` when the release name does not contain `taiga`).

```text
client -> Ingress / HTTPRoute -> taiga-gateway (nginx, :8080)
            /             -> taiga-frontend   (static front, nginx)
            /api/, /admin/ -> taiga-backend    (Django API and admin, gunicorn)
            /static/      -> files copied from the backend image at gateway start
            /media/       -> taiga-protected  (checks the signed URL) -> X-Accel-Redirect -> media volume
            /events       -> taiga-events     (websockets)
taiga-backend, taiga-async -> PostgreSQL, taiga-async-rabbitmq, taiga-events-rabbitmq
taiga-async-beat           -> taiga-async-rabbitmq (periodic tasks for the workers)
taiga-events               -> taiga-events-rabbitmq
```

| Component | Workload | Service (port) | Role | Volumes |
|-----------|----------|----------------|------|---------|
| `backend` | Deployment (`backend.replicaCount`, or an HPA with `backend.autoscaling.enabled`) | `taiga-backend` (8000) | Django API and admin. The image entrypoint runs the database migrations at every start | media on `/taiga-back/media`, `/tmp` (emptyDir) |
| `async` | Deployment (`async.replicaCount`, or an HPA) | none | Celery workers: exports, imports, timelines, notification emails | media, `/tmp` |
| `async-beat` | Deployment (1 replica, `Recreate`) | none | Celery beat scheduler: sends the periodic tasks (notification emails every 2 minutes, token cleanup, telemetry when enabled) to the workers | `/tmp` (schedule state) |
| `events` | Deployment (`events.replicaCount`) | `taiga-events` (8888) | websockets server; health endpoint on 3023 (probes only) | `/tmp` |
| `frontend` | Deployment (`frontend.replicaCount`, or an HPA) | `taiga-frontend` (80, to container port 8080 with the UnxWares image, 80 with the official one) | Taiga front served by nginx | `/tmp` |
| `protected` | Deployment (`protected.replicaCount`) | `taiga-protected` (8003) | checks the signed token of attachment URLs (valid `protected.maxAge` seconds) | `/tmp` |
| `gateway` | Deployment (`gateway.replicaCount`) | `taiga-gateway` (80, to 8080) | nginx reverse proxy, the only entry point. Init container `copy-static` copies the Django static files from the backend image | nginx config (ConfigMap), static files (emptyDir), media (read-only), `/tmp` |
| `async-rabbitmq` | StatefulSet (1 replica) | `taiga-async-rabbitmq` (5672, management 15672) | Celery broker | claim `data-taiga-async-rabbitmq-0` (sub-path `rabbitmq-4`), `/tmp` |
| `events-rabbitmq` | StatefulSet (1 replica) | `taiga-events-rabbitmq` (5672, management 15672) | events broker | claim `data-taiga-events-rabbitmq-0` (sub-path `rabbitmq-4`), `/tmp` |
| `db` (optional, `db.enabled`) | Deployment (1 replica, `Recreate`) | `taiga-db` (5432) | PostgreSQL 17 (18 opt-in) | claim `taiga-db` (`PGDATA=/var/lib/postgresql/data/pgdata`), `/var/run/postgresql`, `/tmp` |

Other objects:

- **Secret** `taiga`: the values the chart generates or receives inline (`secret-key`, `db-password`,
  `async-rabbitmq-password`, `events-rabbitmq-password`, and `postgres-password`, `email-password`,
  `oidc-client-secret` when set). Each key is left out when an existing Secret provides the value. It has
  `helm.sh/resource-policy: keep`, like the claims (see [Uninstalling](#uninstalling)).
- **ConfigMaps**: `taiga-gateway` (nginx `default.conf`, not created when `gateway.configMapName` is set) and
  `taiga-rabbitmq` (`20-taiga.conf`, mounted in both brokers).
- **PersistentVolumeClaims**: `taiga-media` (`global.persistence.media`) and `taiga-db` (`db.persistence`), both with
  `helm.sh/resource-policy: keep`, not created when `existingClaim` is set. The broker claims come from the
  StatefulSets' `volumeClaimTemplates`.
- **ServiceAccount** `taiga` (`global.serviceAccount.create`), with no Role or RoleBinding.
- Optional: an Ingress (`ingress.enabled`), an HTTPRoute (`httpRoute.enabled`), HorizontalPodAutoscalers
  (`backend.autoscaling.enabled`, `async.autoscaling.enabled`, `frontend.autoscaling.enabled`), one NetworkPolicy per
  component (`networkPolicy.enabled`).
- **Test pod** `taiga-test` (`helm test` only, deleted when it succeeds), from the gateway image.

There is no Job or CronJob: migrations run in the backend entrypoint; the beat pod sends the periodic tasks, which
the workers run.

## Images

| Component | Values | `global.imageProvider: unxwares` (default) | `global.imageProvider: upstream` |
|-----------|--------|---------------------------------------------|----------------------------------|
| backend, async, async beat, gateway init container | `backend.image`, `async.image` | `ghcr.io/unxwares/taiga-back:6.10.2` | `docker.io/taigaio/taiga-back:6.10.2` |
| front | `frontend.image` | `ghcr.io/unxwares/taiga-front:6.10.3` (port 8080) | `docker.io/taigaio/taiga-front:6.10.3` (port 80) |
| events | `events.image` | `ghcr.io/unxwares/taiga-events:6.10.0` | `docker.io/taigaio/taiga-events:6.10.0` |
| protected | `protected.image` | `ghcr.io/unxwares/taiga-protected:6.10.1` | `docker.io/taigaio/taiga-protected:6.10.1` |
| bundled PostgreSQL (`db.enabled`) | `db.image` | `ghcr.io/unxwares/postgres:17.12-alpine` | `docker.io/library/postgres:17.12-alpine` |
| brokers | `asyncRabbitmq.image`, `eventsRabbitmq.image` | `docker.io/library/rabbitmq:4.4.1-management-alpine` | same |
| gateway | `gateway.image` | `docker.io/nginx/nginx-unprivileged:1.30.8-alpine-slim` | same |

The UnxWares images are the same Taiga versions, rebuilt every Monday and Thursday from the upstream release sources
on current Alpine bases, with dependencies bumped for known vulnerabilities and the security fixes merged upstream but
not released yet. They run as a non-root user with a read-only root filesystem and no capability, are built for amd64
and arm64, and are signed with cosign (keyless, by the GitHub workflow). Sources, differences from the upstream images,
tags and the signature check: [images/](https://github.com/UnxWares/helm/tree/main/images).

```bash
cosign verify ghcr.io/unxwares/taiga-back:6.10.2 \
  --certificate-identity 'https://github.com/UnxWares/helm/.github/workflows/images.yaml@refs/heads/main' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

`global.imageProvider: upstream` switches the Taiga images and the bundled PostgreSQL to the official ones. It also
changes the front container port (80) and the default security contexts: the official Taiga images start as root,
`chown` their files, then switch user, so the chart gives them the capabilities they need (see [Security](#security)).

The tags of these images are empty by default: the chart fills in the tags of the table. **Set the repository with
every tag you pin.** A tag set without its `image.repository` follows `global.imageProvider` in this release, so it
selects the UnxWares image by default. This is deprecated: chart releases published from 2026-12-30 on select the
official image for it (see [Deprecations](#deprecations)).

- **Mirror or own build**: a component's `image.repository` replaces the provider's repository (an empty
  `image.tag` is the tag of the table above). The security contexts still follow `global.imageProvider` unless you
  set them per component or in `global.podSecurityContext` / `global.securityContext`.
- **Pin a build**: the UnxWares images have one immutable `<version>-<YYYYMMDD>` tag per build, in their own
  repository only. `async.image` runs the backend image: pin both.

  ```yaml
  backend:
    image:
      repository: ghcr.io/unxwares/taiga-back
      tag: 6.10.2-20261201
  async:
    image:
      repository: ghcr.io/unxwares/taiga-back
      tag: 6.10.2-20261201
  ```

- **Pin a digest**: the component images have no digest field; append the digest to the tag, for example
  `backend.image.tag: "6.10.2@sha256:<digest>"` with `backend.image.repository: ghcr.io/unxwares/taiga-back`, which
  renders `ghcr.io/unxwares/taiga-back:6.10.2@sha256:<digest>` (the container runtime then pulls by digest). Set the
  same values on `async.image`. The OIDC override images have their own `digest` field.
- **Gateway**: the official `nginx-unprivileged` image with both providers, rebuilt by NGINX every week and for
  critical vulnerabilities. NGINX publishes it as `docker.io/nginx/nginx-unprivileged` since nginx 1.30.6 (stable);
  the former repository, `docker.io/nginxinc/nginx-unprivileged`, the default of this chart before 2026.11.6, stopped
  receiving updates on 2026-10-23 (its last stable build, `1.30.6-alpine-slim`, has known critical vulnerabilities
  fixed in nginx 1.30.7). `gateway.image.repository` and `gateway.image.tag` are empty by default: the chart fills in
  `docker.io/nginx/nginx-unprivileged` and `1.30.8-alpine-slim`. **Set the repository whenever you set the tag**: a
  tag set alone keeps `docker.io/nginxinc/nginx-unprivileged`, the repository that values written for the previous
  releases paired it with, and an empty tag with a repository ending in `nginxinc/nginx-unprivileged` (a mirror
  included) is `1.30.6-alpine-slim`. The release notes print a warning while the gateway runs that repository (see
  [Upgrading](#to-2026116-postgresql-1712-invitation-tokens-nginx-1308-gateway-image)).
- **Private registry**: `global.imagePullSecrets` applies to every pod. `backend.imagePullSecrets` and
  `frontend.imagePullSecrets` replace it for those pods; the async, async beat and gateway pods, which also run the
  backend image, use both the global and the backend ones.

```yaml
global:
  imagePullSecrets:
    - name: registry-credentials
backend:
  image:
    repository: registry.example.com/taiga/taiga-back
async:
  image:
    repository: registry.example.com/taiga/taiga-back
```

**Known vulnerabilities**: Taiga 6.10 is pinned to Django 3.2, which is end of life, and to bleach 4. The `taiga-back`
image therefore keeps their known vulnerabilities, whichever provider you use; the UnxWares build accepts them
explicitly, with the reason, in
[images/taiga-back/.trivyignore](https://github.com/UnxWares/helm/blob/main/images/taiga-back/.trivyignore), because
the fixes need changes in Taiga itself. The current state of every image is tracked in the
[CVE watch issue](https://github.com/UnxWares/helm/issues?q=is%3Aissue+is%3Aopen+label%3Acve-watch).

## Requirements

Kubernetes: `>=1.27.0-0`

- Helm 3 or 4.
- A PostgreSQL database: an external one (the default, `externalDatabase.enabled: true`) or the bundled PostgreSQL 17
  (`db.enabled: true` with `externalDatabase.enabled: false`; PostgreSQL 18 is opt-in). Taiga creates its tables at
  the first start: the database user needs the right to create tables in its database.
- A default StorageClass, or `storageClass` values, for the claims: media (5Gi, ReadWriteOnce), the two brokers (5Gi
  each) and the bundled database (8Gi). A ReadWriteMany class is needed only to spread backend, async and gateway over
  several nodes.
- To publish Taiga: an Ingress controller that passes websockets on `/events` and accepts uploads up to
  `gateway.clientMaxBodySize` (100M), or the Gateway API CRDs (`gateway.networking.k8s.io/v1` HTTPRoute) and a
  Gateway. A DNS name (`global.domain`) and, with the default `https`/`wss` schemes, a TLS certificate
  (cert-manager or your own Secret).
- Optional: an SMTP server, an OpenID Connect provider, metrics-server for the autoscalers, a network plugin that
  enforces NetworkPolicies for `networkPolicy.enabled`.
- Nodes: the UnxWares images are published for amd64 and arm64. With the default values and the bundled database,
  the pods request about 370m CPU and 1.5 GiB of memory in total.

## Installation

```bash
helm repo add unxwares https://helm.unxwares.studio
helm repo update
helm install taiga unxwares/taiga --namespace taiga --create-namespace -f values.yaml
```

Charts are signed with the UnxWares Helm Charts OpenPGP key (fingerprint
`7902 E52E A435 EF27 C643  2E53 78D6 B532 C599 DA9B`, public key
https://helm.unxwares.studio/pgp-public-key.asc). To verify the package before installing it:

```bash
curl -fsSL https://helm.unxwares.studio/pgp-public-key.asc | gpg --import
gpg --export 7902E52EA435EF27C6432E5378D6B532C599DA9B > ~/.gnupg/unxwares-helm.gpg
helm install taiga unxwares/taiga --namespace taiga --create-namespace -f values.yaml \
  --verify --keyring ~/.gnupg/unxwares-helm.gpg
```

The chart refuses to render with its default values: they select an external database but give no password. A real
install needs at least the public domain, a database and a way in:

```yaml
global:
  domain: taiga.example.com   # the host name users type; every URL Taiga builds uses it
externalDatabase:
  enabled: false
db:
  enabled: true
ingress:
  enabled: true
  className: nginx
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt
  hosts:
    - host: taiga.example.com
      paths:
        - path: /
          pathType: Prefix
  tls:
    - secretName: taiga-tls
      hosts:
        - taiga.example.com
```

The first start of the backend runs every database migration and can take a few minutes (the startup probe allows
ten). Wait for it, then create the first administrator:

```bash
kubectl rollout status -n taiga deploy/taiga-backend --timeout=15m
kubectl exec -it -n taiga deploy/taiga-backend -- python manage.py createsuperuser
```

Log in at `https://taiga.example.com` with that user; the Django admin is at `/admin/`.

To try Taiga without an Ingress, set the domain to the forwarded address (`global.domain` may include a port) and
use plain HTTP:

```bash
helm install taiga unxwares/taiga --namespace taiga --create-namespace \
  --set global.domain=localhost:8080 --set global.scheme=http --set global.websocketsScheme=ws \
  --set externalDatabase.enabled=false --set db.enabled=true
kubectl port-forward -n taiga svc/taiga-gateway 8080:80
# then open http://localhost:8080
```

## Configuration

### Public URL

`global.scheme`, `global.domain` and `global.websocketsScheme` must match the address users type: the front builds
its API and websocket URLs from them (`TAIGA_URL`, `TAIGA_WEBSOCKETS_URL`) and the backend builds links in emails
and API answers from them. Keep `https` and `wss` when TLS is terminated in front of the chart.

`ingress.hosts` and `global.domain` are separate values: set both. The HTTPRoute uses `global.domain` unless
`httpRoute.hostnames` is set.

`global.subPath` is passed to the backend, front and protected containers and used as the HTTPRoute path prefix, but
the built-in gateway configuration serves Taiga at the root of the domain. A sub-path deployment therefore also needs
your own gateway configuration (`gateway.configMapName`, see
[Extra environment, volumes and configuration](#extra-environment-volumes-and-configuration)); the CI does not test
it.

### Database

Enable exactly one of `externalDatabase.enabled` and `db.enabled`: the chart fails with both or none.

**External PostgreSQL** (`externalDatabase.enabled: true`, the default). The password is required, inline (stored in
the chart Secret under `postgres-password`) or through `externalDatabase.existingSecret`, which then provides the host,
port, database, user and password (key names in `externalDatabase.secretKeys`). `externalDatabase.sslmode` (libpq,
default `prefer`) applies in both cases.

```yaml
externalDatabase:
  enabled: true
  host: postgres.databases.svc
  port: 5432
  database: taiga
  username: taiga
  password: change-me
  sslmode: require
```

**Bundled PostgreSQL** (`db.enabled: true`). One pod with the `Recreate` strategy, PostgreSQL 17, data in the
`taiga-db` claim (`db.persistence`). The user and database come from `db.auth.user` and `db.auth.database`; the
password is generated when `db.auth.password` is empty. `db.auth.existingSecret` provides the user and password
instead (keys `POSTGRES_USER` and `POSTGRES_PASSWORD`, names in `db.auth.secretKeys`). PostgreSQL only reads these
values when it initializes an empty data directory: changing them later does not change the database password. There
is no backup, replication or tuning: for production data prefer an operator-managed or external database.

```yaml
externalDatabase:
  enabled: false
db:
  enabled: true
  auth:
    existingSecret: taiga-postgres   # keys: POSTGRES_USER, POSTGRES_PASSWORD
  persistence:
    storageClass: fast-ssd
    size: 20Gi
```

**PostgreSQL 18** is opt-in: the bundled database stays on PostgreSQL 17 by default, because a major version cannot
start on the data directory of the previous one. A new release can start on PostgreSQL 18 directly, with the same
data path (`PGDATA=/var/lib/postgresql/data/pgdata` in the `taiga-db` claim):

```yaml
externalDatabase:
  enabled: false
db:
  enabled: true
  image:
    repository: ghcr.io/unxwares/postgres   # or docker.io/library/postgres, the official image
    tag: 18.7-alpine
```

An existing PostgreSQL 17 database moves to 18 with a dump and a restore: see
[PostgreSQL 17 to 18](#postgresql-17-to-18-bundled-database-opt-in). On a PostgreSQL 17 data directory, the 18 image
does not start (`database files are incompatible with server`) and changes nothing: setting the 17 tag back starts
the database again. A tag in your values replaces the chart default, so update it yourself for each PostgreSQL 18
patch release.

### Brokers

Two single-node RabbitMQ 4.4 StatefulSets: `asyncRabbitmq` for Celery tasks, `eventsRabbitmq` for the websocket
events. They only hold transient messages. Keep `replicaCount: 1`: the chart does not configure a RabbitMQ cluster.

- Credentials: `auth.user` and `auth.vhost` (both `taiga`), `auth.password` generated when empty. With
  `auth.existingSecret`, the user, password and vhost all come from that Secret (keys `RABBITMQ_USER`,
  `RABBITMQ_PASS`, `RABBITMQ_VHOST`). The chart gives backend, async and events complete broker URLs, so any vhost
  works.
- `service.port` is the AMQP port of the broker's Service (the container listens on 5672); every client uses it.
- RabbitMQ creates its default user only on an empty data directory: a new password (or a lost chart Secret) does
  not change the user of an existing broker. See [Troubleshooting](#troubleshooting).
- Persistence: `persistence.enabled` creates a claim through `volumeClaimTemplates`; `persistence.existingClaim` uses
  yours; disabled, the data lives in an emptyDir. The data goes to the `rabbitmq-4` sub-path of the volume.
- RabbitMQ 4.3 and later deny two deprecated features that the Celery workers of Taiga 6.10 use: the chart ships a
  `conf.d` file (`20-taiga.conf`) that permits them. `deprecated_features.permit.transient_nonexcl_queues = true`
  re-allows the transient non-exclusive queues Celery declares. `deprecated_features.permit.global_qos = true`
  re-allows global QoS, a prefetch limit shared by the consumers of a channel, which a worker raises for each task it
  holds until its ETA (each project export schedules its deletion 24 hours later); denied, the prefetch of each worker
  stays fixed (16 by default: 4 processes, multiplier 4), and a worker holding that many delayed tasks receives no
  other task until the first one is due. RabbitMQ logs a warning for each of them at the first use; it will remove
  them in a future major version.
- The management plugin listens on 15672 (Service port `service.managementPort`), inside the cluster only.

```yaml
asyncRabbitmq:
  auth:
    existingSecret: taiga-async-broker   # keys: RABBITMQ_USER, RABBITMQ_PASS, RABBITMQ_VHOST
  persistence:
    size: 1Gi
eventsRabbitmq:
  persistence:
    enabled: false
```

### Media persistence

Attachments and exports live in one volume, `global.persistence.media` (claim `taiga-media`, 5Gi, kept on
uninstall), mounted by the backend and async pods on `/taiga-back/media` and read-only by the gateway. Attachments
are served by `taiga-protected`, which checks the signed token of each URL (valid `protected.maxAge` seconds) before
nginx streams the file.

- **ReadWriteOnce** (default): the chart adds a required pod affinity so that async and gateway pods run on the node
  of a backend pod. It adds it only when the component has no affinity of its own: if you set `global.pod.affinity`
  or a component `affinity`, keep these pods together yourself.
- **ReadWriteMany**: no affinity is added; backend, async and gateway can run on any node.
- An existing claim (`existingClaim`, or a claim created by a previous release) keeps the access mode it was created
  with. `ReadWriteOncePod` is refused.
- Without `global.persistence.media`, uploads go to a volume of the backend pod: they cannot be downloaded through
  the gateway and are lost at the next restart. Keep it enabled.

```yaml
global:
  persistence:
    media:
      storageClass: nfs-client
      accessMode: ReadWriteMany
      size: 20Gi
```

Django static files need no volume: the gateway's init container copies them from the backend image.

### Exposure

Everything goes through the `taiga-gateway` Service (port `gateway.service.port`, 80), which routes `/`, `/api/`,
`/admin/`, `/static/`, `/media/` and `/events` (websockets). The other Services are internal.

**Ingress** (`ingress.enabled`): every path of `ingress.hosts` goes to the gateway. Websockets on `/events` must
pass, and the controller's body size limit must allow uploads (the gateway allows `gateway.clientMaxBodySize`). With
ingress-nginx:

```yaml
ingress:
  enabled: true
  className: nginx
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt
    nginx.ingress.kubernetes.io/proxy-body-size: 100m
    nginx.ingress.kubernetes.io/proxy-read-timeout: "3600"
    nginx.ingress.kubernetes.io/proxy-send-timeout: "3600"
  hosts:
    - host: taiga.example.com
      paths:
        - path: /
          pathType: Prefix
  tls:
    - secretName: taiga-tls
      hosts:
        - taiga.example.com
```

**Gateway API** (`httpRoute.enabled`): one HTTPRoute with a `PathPrefix` rule to the gateway Service, attached to
`httpRoute.parentRefs`, for `httpRoute.hostnames` (default: `global.domain`). TLS is configured on the Gateway
listener. If your implementation closes idle connections, raise its timeout for the websockets.

```yaml
global:
  domain: taiga.example.com
httpRoute:
  enabled: true
  parentRefs:
    - name: public
      namespace: gateway-system
      sectionName: https
```

**Service type**: `gateway.service.type: LoadBalancer` (or `NodePort`) publishes the gateway directly. It speaks plain
HTTP on that port: terminate TLS in front of it, or use `http`/`ws` in `global.scheme`/`global.websocketsScheme`.

### TLS

The chart never terminates TLS: the gateway and every internal Service speak plain HTTP, AMQP or PostgreSQL inside the
cluster. Terminate TLS on the Ingress (`ingress.tls`, for example with cert-manager) or on the Gateway listener,
and keep `global.scheme: https` and `global.websocketsScheme: wss`. Behind such a proxy, OIDC needs
`global.oidc.backend.useXForwardedHost: true` (see below). For an external database, use
`externalDatabase.sslmode: require` or `verify-full`.

### Secrets

The chart Secret (`taiga`) holds what the chart generates and what you give inline:

| Key | Value | Generated when empty |
|-----|-------|----------------------|
| `secret-key` | `global.secretKey` (Django key, shared by backend, async, events and protected) | yes, 64 characters |
| `db-password` | `db.auth.password` (bundled database) | yes, 32 characters |
| `async-rabbitmq-password`, `events-rabbitmq-password` | `asyncRabbitmq.auth.password`, `eventsRabbitmq.auth.password` | yes, 32 characters |
| `postgres-password` | `externalDatabase.password` | no (required) |
| `email-password` | `backend.email.password` | no |
| `oidc-client-secret` | `global.oidc.clientSecret` | no |

Generated values are read back from the existing Secret (Helm `lookup`) at each upgrade, so they stay the same.
`lookup` needs access to the cluster: with `helm template`, a client-side `--dry-run`, or a GitOps tool that renders
the chart that way (Argo CD), new random values are produced at every render. In that case set the values
explicitly or use existing Secrets, so that the chart Secret has nothing to generate.

Existing Secrets (key names can be changed in the matching `secretKeys`):

| Value | Keys |
|-------|------|
| `global.existingSecret` | `SECRET_KEY`; `POSTGRES_USER` and `POSTGRES_PASSWORD` with the bundled database; `RABBITMQ_USER` and `RABBITMQ_PASS` (shared by both brokers) |
| `db.auth.existingSecret` | `POSTGRES_USER`, `POSTGRES_PASSWORD` |
| `externalDatabase.existingSecret` | `database-host`, `database-port`, `database-name`, `database-username`, `database-password` |
| `asyncRabbitmq.auth.existingSecret`, `eventsRabbitmq.auth.existingSecret` | `RABBITMQ_USER`, `RABBITMQ_PASS`, `RABBITMQ_VHOST` |
| `backend.email.existingSecret` | `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` |
| `global.oidc.existingSecret` | `oidc-client-id`, `oidc-client-secret` |

A component's own existing Secret wins over `global.existingSecret`.

```bash
kubectl create secret generic taiga-secrets -n taiga \
  --from-literal=SECRET_KEY="$(openssl rand -hex 32)" \
  --from-literal=POSTGRES_USER=taiga --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 16)" \
  --from-literal=RABBITMQ_USER=taiga --from-literal=RABBITMQ_PASS="$(openssl rand -hex 16)"
```

```yaml
global:
  existingSecret: taiga-secrets   # keys: SECRET_KEY, POSTGRES_USER, POSTGRES_PASSWORD, RABBITMQ_USER, RABBITMQ_PASS
```

Changing the Django key logs every user out. The Taiga pods (backend, async, async beat, events, protected) and the
brokers restart when a value of the chart Secret changes (a `checksum/secret` annotation holds the checksum of its
data); the bundled database does not (PostgreSQL only reads its password when it initializes its data). The brokers
also restart when their configuration changes, and the gateway when its nginx configuration changes
(`checksum/config`). A chart upgrade that changes none of these, nor the pod spec of a component, restarts nothing:
the checksums cover the data only, and the pod templates carry no chart or application version label. Changes to
your own Secrets restart nothing.

The chart Secret is kept when the release is uninstalled (`helm.sh/resource-policy: keep`), like the database and
media claims: a new install with the same release name in the same namespace takes it over, and `lookup` reads the
generated values back, so the kept database and brokers still accept them.

### Authentication and SSO

Local accounts work out of the box. `global.oidc.enabled` adds an OpenID Connect login button, with the
[UnxWares/taiga-contrib-oidc-auth](https://github.com/UnxWares/taiga-contrib-oidc-auth) plugin (built into the
UnxWares images).

- `global.oidc.issuer`, `global.oidc.clientId` and `global.oidc.clientSecret` (stored in the chart Secret), or
  `global.oidc.existingSecret` with the client ID and secret. The client secret is required.
- The plugin does not use OIDC discovery: unless `global.oidc.endpoints.*` are set, it derives the endpoints from the
  issuer with the Keycloak layout (`<issuer>/protocol/openid-connect/auth`, `/token`, `/userinfo`, `/certs`). For
  Keycloak, give the realm URL without a trailing slash; for any other provider, set the four endpoints.
- Register `<global.scheme>://<global.domain>/api/oidc/callback/` as the redirect URI in the provider. ID tokens must
  be signed with RS256.
- Behind a proxy that terminates TLS, set `global.oidc.backend.useXForwardedHost: true`: Django then trusts the
  `X-Forwarded-Proto` header and builds an `https` redirect URI.
- `global.oidc.frontend.buttonText` is the button label; `global.oidc.frontend.enableDefaultLogin: false` hides the
  username and password form.
- With `global.imageProvider: upstream`, the official images have no OIDC plugin: set OIDC-enabled images in both
  `global.oidc.backend.overrideImage` and `global.oidc.frontend.overrideImage` (the chart fails otherwise).
- Claim mapping and other plugin settings (`OIDC_CLAIM_USERNAME`, `OIDC_CLAIM_EMAIL`...) are environment variables
  of the backend: set them in `backend.extraEnv` (see the plugin README).

Keycloak:

```yaml
global:
  oidc:
    enabled: true
    issuer: https://keycloak.example.com/realms/example   # no trailing slash
    existingSecret: taiga-oidc   # keys: oidc-client-id, oidc-client-secret
    frontend:
      buttonText: Log in with Keycloak
    backend:
      useXForwardedHost: true
```

Authentik (or any provider whose endpoints do not follow the Keycloak layout):

```yaml
global:
  oidc:
    enabled: true
    issuer: https://auth.example.com/application/o/taiga/
    clientId: taiga
    clientSecret: change-me   # stored in the chart Secret; prefer existingSecret
    endpoints:
      authorization: https://auth.example.com/application/o/authorize/
      token: https://auth.example.com/application/o/token/
      userinfo: https://auth.example.com/application/o/userinfo/
      jwks: https://auth.example.com/application/o/taiga/jwks/
    frontend:
      buttonText: Log in with Authentik
      enableDefaultLogin: false
    backend:
      useXForwardedHost: true
```

### Email

`backend.email` configures Django's mail for the backend and the async workers. The default `console` backend only
prints emails in the logs of the backend and async pods (no email leaves the cluster). For SMTP, `useTLS` is STARTTLS
(usually port 587) and `useSSL` implicit TLS (usually 465); the password goes inline (`backend.email.password`, stored
in the chart Secret) or through `backend.email.existingSecret`.

```yaml
backend:
  email:
    backend: smtp
    host: smtp.example.com
    port: 587
    useTLS: true
    defaultFrom: taiga@example.com
    existingSecret: taiga-smtp   # keys: EMAIL_HOST_USER, EMAIL_HOST_PASSWORD
```

### Resources and autoscaling

Every component has requests and memory limits (no CPU limit), set in `<component>.resources`. `global.resources`
only applies to a component whose `resources` is `null`, since every component has defaults:

```yaml
global:
  resources:
    requests:
      cpu: 50m
      memory: 128Mi
events:
  resources: null   # use global.resources
```

`backend.autoscaling`, `async.autoscaling` and `frontend.autoscaling` create an `autoscaling/v2`
HorizontalPodAutoscaler on CPU (`targetCPUUtilizationPercentage`, and memory with
`targetMemoryUtilizationPercentage`); `replicaCount` is then ignored. They need metrics-server. The async workers can
be scaled freely: the beat scheduler is a separate single pod (`async.beat.resources`). Each worker pod runs 4 Celery
processes by default; `async.extraArgs: ["--concurrency", "2"]` changes that.

```yaml
backend:
  replicaCount: 2
  resources:
    requests:
      cpu: 250m
      memory: 512Mi
    limits:
      memory: 2Gi
frontend:
  autoscaling:
    enabled: true
    minReplicas: 2
    maxReplicas: 4
    targetCPUUtilizationPercentage: 70
```

Probes: the liveness and readiness probes of backend, front, events, protected and gateway are merged with
`global.defaultProbes` (values set on the probe win). The backend also has a startup probe of up to ten minutes
(`backend.startupProbe`) for the migrations. The bundled database uses `pg_isready` (`db.healthcheck`), the brokers
`rabbitmq-diagnostics`.

### Scheduling

`global.pod.nodeSelector`, `global.pod.tolerations` and `global.pod.affinity` apply to every pod; a component's own
`nodeSelector`, `tolerations` or `affinity` replaces the global one. Setting an affinity removes the pod affinity the
chart adds for a ReadWriteOnce media volume (see [Media persistence](#media-persistence)). The chart has no value for
topology spread constraints, priority classes or PodDisruptionBudgets.

```yaml
global:
  pod:
    nodeSelector:
      kubernetes.io/arch: arm64
    tolerations:
      - key: dedicated
        operator: Equal
        value: taiga
        effect: NoSchedule
db:
  nodeSelector:
    node-role.example.com/database: "true"
```

### NetworkPolicy

`networkPolicy.enabled: true` creates one NetworkPolicy per component (ingress rules only). It needs a network
plugin that enforces NetworkPolicies (Calico, Cilium, the kindnet of recent kind releases...); others ignore them.

| Component | Accepts connections from | Port |
|-----------|--------------------------|------|
| gateway | `networkPolicy.ingressFrom` (any source when empty) and the pods of the release | 8080 |
| frontend, backend, protected, events | the gateway | their HTTP port |
| async-rabbitmq | backend, async, async beat | AMQP (the management port accepts no pod) |
| events-rabbitmq | backend, async, async beat, events | AMQP (the management port accepts no pod) |
| db (bundled) | backend, async | 5432 |
| async, async beat | nothing (they listen on no port) | |

Kubelet probes and `kubectl port-forward` are not affected. Egress is not restricted: the backend and the workers
reach your external database, SMTP server and OpenID Connect provider as before. Name your Ingress controller or
Gateway in `ingressFrom` to close the gateway to the rest of the cluster:

```yaml
networkPolicy:
  enabled: true
  ingressFrom:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: ingress-nginx
```

### Extra environment, volumes and configuration

- `global.extraEnv` and `global.extraEnvFrom` go to every Taiga container (backend, async, front, events,
  protected); `<component>.extraEnv` and `<component>.extraEnvFrom` to one of them. Taiga settings that the chart
  does not model are environment variables of the images: see the
  [Taiga documentation](https://docs.taiga.io/). For example, public registration:

  ```yaml
  backend:
    extraEnv:
      - name: PUBLIC_REGISTER_ENABLED
        value: "True"
  frontend:
    extraEnv:
      - name: PUBLIC_REGISTER_ENABLED
        value: "true"
      - name: DEFAULT_LANGUAGE
        value: fr
  ```

- `async.command` replaces the worker command and `async.extraArgs` adds arguments to it (Celery options such as
  `--concurrency` or `-Q`). A command that starts a beat scheduler (the image's `docker/async_entrypoint.sh`, `-B`,
  `--beat`) is refused: the beat pod already runs it.
- `extraVolumes` and `extraVolumeMounts` exist on backend, async (also mounted in the beat pod), front and gateway
  (for example a custom `settings/config.py` for the backend, or a `conf.json` for the front, see the comments in
  `values.yaml`). In the UnxWares backend image, `settings/config.py` also holds the OIDC settings: start from the
  file of the image.
- `gateway.configMapName`: an existing ConfigMap whose `default.conf` key replaces the built-in nginx configuration.
  It must listen on 8080 (the gateway runs as uid 101). Start from the built-in one, which the chart no longer renders
  once `gateway.configMapName` is set:
  `helm template taiga unxwares/taiga -f values.yaml -s templates/gateway/configmap.yaml`.
- `<component>.podAnnotations` and `<component>.podLabels` add metadata to the pods.
- `global.telemetry.enabled` (default `false`) sends anonymous usage data to Taiga.
- `global.serviceAccount` controls the service account (created by default, token not mounted).

## Examples

### Small team: bundled PostgreSQL, ingress-nginx, SMTP

```yaml
global:
  domain: taiga.example.com
externalDatabase:
  enabled: false
db:
  enabled: true
  persistence:
    size: 10Gi
backend:
  email:
    backend: smtp
    host: smtp.example.com
    port: 587
    useTLS: true
    defaultFrom: taiga@example.com
    existingSecret: taiga-smtp   # keys: EMAIL_HOST_USER, EMAIL_HOST_PASSWORD
ingress:
  enabled: true
  className: nginx
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt
    nginx.ingress.kubernetes.io/proxy-body-size: 100m
    nginx.ingress.kubernetes.io/proxy-read-timeout: "3600"
  hosts:
    - host: taiga.example.com
      paths:
        - path: /
          pathType: Prefix
  tls:
    - secretName: taiga-tls
      hosts:
        - taiga.example.com
```

### External PostgreSQL and an Ingress with TLS

```yaml
global:
  domain: taiga.example.com
externalDatabase:
  enabled: true
  host: postgres.databases.svc
  database: taiga
  username: taiga
  existingSecret: taiga-db   # keys: database-host, database-port, database-name, database-username, database-password
  sslmode: require
ingress:
  enabled: true
  className: nginx
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt
    nginx.ingress.kubernetes.io/proxy-body-size: 100m
    nginx.ingress.kubernetes.io/proxy-read-timeout: "3600"
  hosts:
    - host: taiga.example.com
      paths:
        - path: /
          pathType: Prefix
  tls:
    - secretName: taiga-example-com-tls
      hosts:
        - taiga.example.com
```

With `existingSecret`, the connection settings come from the Secret: `host`, `database` and `username` are ignored.

### Gateway API, shared media and several replicas

```yaml
global:
  domain: taiga.example.com
  persistence:
    media:
      storageClass: nfs-client
      accessMode: ReadWriteMany
      size: 50Gi
externalDatabase:
  enabled: true
  existingSecret: taiga-db   # keys: database-host, database-port, database-name, database-username, database-password
  sslmode: require
backend:
  replicaCount: 2
frontend:
  replicaCount: 2
gateway:
  replicaCount: 2
httpRoute:
  enabled: true
  parentRefs:
    - name: public
      namespace: gateway-system
      sectionName: https
```

### GitOps (Argo CD, Flux): nothing generated by the chart

The chart Secret then has nothing to generate, so rendering without cluster access gives the same manifests every
time.

```yaml
global:
  domain: taiga.example.com
  existingSecret: taiga-secrets   # keys: SECRET_KEY, POSTGRES_USER, POSTGRES_PASSWORD, RABBITMQ_USER, RABBITMQ_PASS
  oidc:
    enabled: true
    issuer: https://keycloak.example.com/realms/example
    existingSecret: taiga-oidc   # keys: oidc-client-id, oidc-client-secret
    backend:
      useXForwardedHost: true
externalDatabase:
  enabled: false
db:
  enabled: true
backend:
  email:
    backend: smtp
    host: smtp.example.com
    port: 465
    useSSL: true
    defaultFrom: taiga@example.com
    existingSecret: taiga-smtp   # keys: EMAIL_HOST_USER, EMAIL_HOST_PASSWORD
ingress:
  enabled: true
  className: nginx
  hosts:
    - host: taiga.example.com
      paths:
        - path: /
          pathType: Prefix
  tls:
    - secretName: taiga-tls
      hosts:
        - taiga.example.com
```

### Official Taiga images

```yaml
global:
  imageProvider: upstream
  domain: taiga.example.com
externalDatabase:
  enabled: false
db:
  enabled: true
ingress:
  enabled: true
  className: nginx
  hosts:
    - host: taiga.example.com
      paths:
        - path: /
          pathType: Prefix
  tls:
    - secretName: taiga-tls
      hosts:
        - taiga.example.com
```

## Security

Defaults of the Taiga pods (backend, async, async beat, events, protected, front), when their `podSecurityContext`
and `securityContext` and the global ones are empty (the async beat pod uses the `async` values):

| | `unxwares` images (default) | `upstream` images |
|-|-----------------------------|-------------------|
| User | uid/gid 999 (front: 101), `runAsNonRoot` | root at start, then uid 999 through the image entrypoints (async and beat: `gosu taiga` in the chart's command) |
| Root filesystem | read-only (`/tmp` and media are volumes) | writable |
| Capabilities | all dropped | all dropped, then `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `SETUID`, `SETGID` added (front: `CHOWN`, `DAC_OVERRIDE`, `SETUID`, `SETGID`, `NET_BIND_SERVICE`) |
| Privilege escalation | not allowed | not allowed |
| seccomp | `RuntimeDefault` | `RuntimeDefault` |
| fsGroup | 999 on backend and async (media volume) | same |

The gateway (uid 101), the bundled PostgreSQL (uid 70) and the brokers (uid 100, gid 101) run as non-root with a
read-only root filesystem, no capability, no privilege escalation and seccomp `RuntimeDefault` with both providers
(their own `podSecurityContext`/`securityContext` values). With the UnxWares images every pod of the chart meets the
`restricted` Pod Security Standard; with the official images the Taiga pods need `baseline`.

- **Service account**: one ServiceAccount, no RBAC, token not mounted (`global.serviceAccount.automount: false`):
  Taiga never calls the Kubernetes API.
- **Secrets**: passwords and keys reach the containers as environment variables through `secretKeyRef`. The broker
  URLs are assembled by Kubernetes `$(VAR)` expansion, so no password appears in the pod spec; they are visible in the
  container environment to anyone allowed to `exec` into the pods. User names, the SMTP user and the OIDC client ID
  are plain values in the pod spec unless they come from an existing Secret.
- **What is exposed**: only the gateway, and only through the Ingress, the HTTPRoute or a `LoadBalancer`/`NodePort`
  gateway Service you enable. It serves the front, the API, `/static/` (public files), `/media/` (only with a valid
  signed URL, checked by `taiga-protected`) and the Django admin on `/admin/`. Every other Service is `ClusterIP`.
- **NetworkPolicy**: with `networkPolicy.enabled`, only the gateway accepts connections from outside the release;
  the database and the brokers only accept the components that use them (see [NetworkPolicy](#networkpolicy)).
  Disabled by default: any pod of the cluster can then reach every Service of the release.
- **Telemetry** is off by default (`global.telemetry.enabled`).

Caveats:

- Taiga 6.10 is pinned to Django 3.2, which is end of life, and to bleach 4: the `taiga-back` image keeps their known
  vulnerabilities with both providers (accepted with the reason in `images/taiga-back/.trivyignore`), because the
  fixes need changes in Taiga itself. Follow the
  [CVE watch issue](https://github.com/UnxWares/helm/issues?q=is%3Aissue+is%3Aopen+label%3Acve-watch).
- The Django admin (`/admin/`) is reachable by everyone who reaches Taiga, protected by the Django login only.
  Restrict it at your Ingress or Gateway, or with your own gateway configuration, if you do not need it.
- Traffic inside the cluster (gateway to components, brokers, bundled database) is not encrypted.
- The broker users are the RabbitMQ default users of the image, with the administrator tag; the management API
  listens on port 15672, reachable inside the cluster unless `networkPolicy.enabled` is set.
- The official images (`upstream`) start as root, need capabilities and write to their root filesystem at start: the
  chart does not make it read-only for them.

## Testing

On every pull request, the repository CI runs (the chart-testing steps only for the charts the pull request
changes):

- `helm lint --strict` with Helm 3.22 and Helm 4.3, on the default values and on each `ci/*-values.yaml`
  (`ci/default-values.yaml`: UnxWares images, bundled PostgreSQL and the NetworkPolicies; `ci/postgres18-values.yaml`:
  the same on PostgreSQL 18, the opt-in major version; `ci/upstream-values.yaml`: the same stack on the official
  images, without NetworkPolicies). With the default values the chart refuses to render (no database password),
  which `helm lint` only reports as information.
- kubeconform (strict, Kubernetes 1.31.0 and 1.34.0) on the manifests rendered from each `ci/*-values.yaml` (the
  default values are skipped because they need user input).
- `ct lint` (chart-testing: version increment, `Chart.yaml` schema, YAML lint, `helm lint`) and `ct install` on a kind
  cluster, once per `ci/*-values.yaml`: the whole stack is installed and must become ready within 600 seconds,
  backend migrations included, then `helm test` runs (below). kind enforces the NetworkPolicies, so the default
  values check that they let Taiga work. When the pull request changes the `postgres` images, they are built and
  loaded into kind first, so that the new PostgreSQL versions are installed before they are published.
- `ah lint` (Artifact Hub metadata) and a check that `README.md` and `values.schema.json` match what
  `generate-schemas.sh` produces.

`helm test` (pod `taiga-test`, from the gateway image) only reads, through the gateway: the API answers on
`/api/v1/`, the front serves its page and a `conf.json` that points to `global.scheme`/`global.domain` for the API
and `global.websocketsScheme` for the events, the Django static files are served, `/events` accepts a websocket
handshake, and `taiga-protected` refuses an attachment URL without a signed token. It creates no account and no data,
so it can run on a production release: `helm test taiga -n taiga`.

The end-to-end test (`.github/workflows/e2e.yaml`, script `.github/scripts/taiga-e2e.sh`) runs on the pull requests
that touch the chart, the Taiga or PostgreSQL images or the script, on every push to main and every week. It builds
the `taiga-back`, `taiga-front`, `taiga-events`, `taiga-protected` and `postgres` images of the commit, loads them
into kind and installs the chart with `ci/default-values.yaml`, two async workers, and the events broker on another
port and vhost than the defaults. After `helm test`, through the gateway as a browser would:

- the front serves its page and its configuration;
- a superuser created with `kubectl exec ... python manage.py createsuperuser` logs in through the API and gets a
  token (a wrong password gets 401);
- a project and a user story are created, read back and listed;
- a websocket client subscribed on `/events` with that token receives the change of the user story (backend, events
  broker, taiga-events and gateway together);
- an attachment is uploaded, then downloaded back unchanged through its signed URL, and refused (403) without the
  token or with a forged one;
- a project export written by a worker is downloaded through the gateway, after 64 delayed tasks (due the next day)
  have been sent to the workers, more than their prefetch: the workers raise their prefetch for them (global QoS);
- an e-mail address is invited to the project: the invitation token is a random (version 4) UUID, the invitation
  answers with it, and refuses it (404) once it has expired (upstream fixes of the `taiga-back` image);
- the beat pod sends the periodic tasks, and the two workers receive at most one per period (a scheduler in each
  worker would send more);
- the brokers log no deprecated feature denied to a client, and the async broker logs the global QoS of the workers
  as permitted; `taiga-protected` starts its gunicorn workers, logs no error, and runs the gunicorn release of its
  `requirements.txt`;
- from a pod outside the release, the gateway answers and every other Service port (front, backend, protected,
  events, both brokers with their management ports, database) is closed by the NetworkPolicies.

Then the release is upgraded to the same chart under another chart version and `appVersion`, with the same values:
no Deployment or StatefulSet may change its pod template (the generated values of the chart Secret are read back, and
must give the checksums of the install). A second upgrade that changes `gateway.clientMaxBodySize` must change the
gateway's pod template only.

Then the release is uninstalled and installed again: the kept Secret, database and broker volumes must work together
(the projects of the first pass are still there), and `helm test` and the same checks pass again.

Not tested: external PostgreSQL, OIDC, SMTP, Ingress and HTTPRoute, `global.subPath`, autoscaling, the upstream images
beyond the chart-testing install, PostgreSQL 18 beyond the chart-testing install, the move of a database from
PostgreSQL 17 to 18, and upgrades from previous chart versions (their data and images; the upgrade above only checks
what restarts).

The UnxWares images are built and scanned with Trivy by a separate workflow (see
[images/](https://github.com/UnxWares/helm/tree/main/images)).

Unit tests (`tests/*_test.yaml`, [helm-unittest](https://github.com/helm-unittest/helm-unittest), run by
`.github/workflows/unit.yaml` on pull requests, every push to main and every Tuesday) render the chart without a
cluster and check the security contexts of every pod with both image providers, the image selection (`imageProvider`,
repository, tag, OIDC images) and the release notes warning for a tag pinned without a repository, the message of
every required value, the chart Secret (values generated once and read back at upgrade, existing Secrets), credentials
through `secretKeyRef` only and the broker URLs, the probes, the media, database and broker volumes with the pod
affinity of a ReadWriteOnce media volume, the Services, the NetworkPolicies, the gateway configuration, the checksum
annotations (the same with another chart or application version, also with the generated values kept in the release
Secret, and changed by a value the pods read) and the labels of the pod templates, the `helm test` pod and the
examples of this README. They also check the rendering of what the end-to-end test does not
run: external PostgreSQL, OIDC, SMTP, Ingress, HTTPRoute, `global.subPath` and autoscaling.

## Operations

**Backup.** Back up the database and the media volume together. Brokers only hold transient messages. Keep a copy of
the chart Secret (or of your own Secrets): the database and the brokers keep the passwords they were created with.

```bash
# Bundled PostgreSQL (with an external database, use your usual tools)
kubectl exec -n taiga deploy/taiga-db -- pg_dump -U taiga -Fc taiga > taiga.dump
# Media (attachments, exports)
kubectl exec -n taiga deploy/taiga-backend -- tar -C /taiga-back/media -cf - . > taiga-media.tar
# Generated secrets
kubectl get secret -n taiga taiga -o yaml > taiga-secret.yaml
```

**Restore.**

```bash
kubectl exec -i -n taiga deploy/taiga-db -- pg_restore -U taiga -d taiga --clean --if-exists --no-owner < taiga.dump
kubectl exec -i -n taiga deploy/taiga-backend -- tar -C /taiga-back/media -xf - < taiga-media.tar
kubectl rollout restart -n taiga deploy/taiga-backend deploy/taiga-async
```

Replace `-U taiga` and the database name if you changed `db.auth.user` or `db.auth.database`. Projects can also be
exported and imported one by one from the Taiga interface.

**Scaling.**

- Front, events and protected are stateless. Backend, async and gateway mount the media volume: with ReadWriteOnce,
  all their pods run on the same node.
- The async workers scale with `async.replicaCount` or `async.autoscaling`: the Celery beat scheduler runs in the
  separate `taiga-async-beat` pod (one replica, `Recreate` strategy), so each periodic task is sent once whatever the
  number of workers. Its schedule state lives in `/tmp`: after a restart, the intervals start again from the restart.
- The brokers and the bundled database are single pods: keep `replicaCount: 1` on the brokers.

**Logs and commands.**

```bash
kubectl get pods -n taiga -l app.kubernetes.io/instance=taiga
kubectl logs -n taiga deploy/taiga-backend      # migrations at start, then gunicorn access log
kubectl logs -n taiga deploy/taiga-async        # Celery tasks
kubectl logs -n taiga deploy/taiga-async-beat   # beat banner (Taiga's logging hides its later messages)
kubectl logs -n taiga deploy/taiga-events
kubectl logs -n taiga deploy/taiga-gateway      # nginx access log
kubectl exec -it -n taiga deploy/taiga-backend -- python manage.py changepassword <user>
kubectl exec -n taiga taiga-async-rabbitmq-0 -- rabbitmqctl list_queues -p taiga
kubectl port-forward -n taiga svc/taiga-async-rabbitmq 15672   # management UI, broker user and password
```

## Deprecations

These still work, but are deprecated. A deprecated item is removed or changed at the earliest 30 days after the
release that deprecated it, in a release that says so in its changes and in [Upgrading](#upgrading); the list is
also in `deprecations.yaml`.

| Deprecated | Replacement | Deprecated since | Changed not before |
|------------|-------------|------------------|--------------------|
| A tag set without a repository selects the image of `global.imageProvider` (the UnxWares image by default): `backend.image.tag`, `async.image.tag`, `frontend.image.tag`, `events.image.tag`, `protected.image.tag` or `db.image.tag` (a digest appended to the tag included) without the `repository` of the same image | Set the repository with the tag | 2026.11.8 (2026-11-30) | 2026-12-30 |

Chart releases published from 2026-12-30 on make a tag without a repository select the official image:
`docker.io/taigaio/taiga-back`, `taiga-front`, `taiga-events`, `taiga-protected`, and `docker.io/library/postgres` for
the bundled database. These were the default repositories up to 2026.10.2, and the values that pin a tag alone were
written for them. With `global.imageProvider: upstream`, nothing changes. Until then, the release notes print a
`WARNING` for each such tag; set the repository now (see
[To 2026.11.8](#to-2026118-tags-pinned-without-a-repository-gunicorn-27)). The gateway is not concerned: a
`gateway.image.tag` set alone already keeps the repository of the previous releases.

## Upgrading

```bash
helm repo update
helm upgrade taiga unxwares/taiga --namespace taiga -f values.yaml
```

Read the notes of every version between yours and the target, and back up first. Database migrations run when the new
backend pod starts. Generated secrets are kept (see [Secrets](#secrets)).

### To 2026.11.9 (pods restart only when what they read changes)

Up to 2026.11.8, every chart upgrade restarted every pod, the brokers and the bundled PostgreSQL included: the
`checksum/secret` and `checksum/config` annotations hashed the whole rendered Secret and ConfigMaps, whose labels carry
the chart version, and the pod templates carried the `helm.sh/chart` and `app.kubernetes.io/version` labels.

- The annotations now hash the data of the Secret and ConfigMaps only, and the pod templates carry the selector
  labels, `app.kubernetes.io/component` and `app.kubernetes.io/managed-by`. The Deployments, StatefulSets and the
  other objects keep all their labels. A selector or a dashboard that reads `helm.sh/chart` or
  `app.kubernetes.io/version` on the pods should read them on the Deployments and StatefulSets, or set them with
  `<component>.podLabels` (each change of such a label then restarts the pods, as before).
- **This upgrade restarts every pod once**, the brokers and the bundled database included, since their annotations
  and labels change. After that, a chart upgrade restarts only the pods whose spec or data changed: a new image, a new
  value of the chart Secret, a new gateway or broker configuration.
- A value generated into the chart Secret is now drawn once per rendering: the annotations used to hash other random
  values than the Secret's, so the first upgrade after an install restarted the Taiga pods and the brokers.

Nothing to change in your values.

### To 2026.11.8 (tags pinned without a repository, gunicorn 27)

The chart renders the same image references as 2026.11.7 with the same values; only the `taiga-protected` image is
rebuilt under its tag (below).

- **Tags pinned without a repository**: with `global.imageProvider: unxwares` (the default), a `backend.image.tag`,
  `async.image.tag`, `frontend.image.tag`, `events.image.tag`, `protected.image.tag` or `db.image.tag` (with
  `db.enabled`) set without the `repository` of the same image now prints a `WARNING` in the release notes: that
  meaning is deprecated (see [Deprecations](#deprecations)). Set the image you run now, so that the change of
  2026-12-30 changes nothing for you:
  - a UnxWares build (`6.10.2`, `6.10.2-<YYYYMMDD>`, a tag with a digest of `ghcr.io/unxwares/...`): set its
    repository, `ghcr.io/unxwares/taiga-back` and so on (`ghcr.io/unxwares/postgres` for `db.image`);
  - tags copied from the previous defaults of the chart (`6.10.2`, `6.10.3`, `6.10.0`, `6.10.1`, `17.12-alpine`):
    remove them, the chart fills in the same tags, or set the repository;
  - an official tag that the UnxWares repositories do not have (`6.10.1` on `backend.image`, `6.9.0`...): such a pin
    runs into `ImagePullBackOff` since 2026.10.3. For the Taiga images, set `global.imageProvider: upstream`: a tag
    alone then selects `docker.io/taigaio/...`, with the security contexts and commands the official images need
    (with the UnxWares provider, setting only their repository keeps the UnxWares security contexts, with which they
    cannot start). For `db.image`, set `db.image.repository: docker.io/library/postgres`: the bundled database runs
    both images with the same security contexts.

  ```yaml
  protected:
    image:
      repository: ghcr.io/unxwares/taiga-protected
      tag: 6.10.1-20261201
  ```

- The tags of these images are now empty by default, and the chart fills in the same tags as before: a tag in your
  values is then always a pin of yours. An empty tag is no longer refused.
- **taiga-protected, same tag (`6.10.1`)**: gunicorn 26.2.0 → 27.0.1. It bounds the chunked framing lines of HTTP/1
  requests (a chunk-size line or trailer section that never ended kept a worker busy) and rejects more malformed
  requests with `400` (chunk data not followed by CRLF, a `Content-Length` that is not plain digits, a
  `Transfer-Encoding` that does not end with `chunked`). The gateway sends nothing of the kind: attachments are
  served as before. A node that already has the image keeps its copy with `pullPolicy: IfNotPresent`: set the dated
  tag of a build published after this release with `protected.image.repository: ghcr.io/unxwares/taiga-protected`,
  or `pullPolicy: Always` and restart the pods.

### To 2026.11.7 (global QoS on the brokers, Django CVE-2026-84429)

- **Brokers**: `20-taiga.conf` now also permits global QoS (see [Brokers](#brokers)), so the Celery workers can raise
  their prefetch for the tasks they hold until their ETA, as they did before RabbitMQ 4.3. The brokers restart once
  to read it, on their volumes, and the workers reconnect by themselves: a worker that had stopped receiving tasks,
  holding a full prefetch of delayed ones, receives them again. Nothing to change in your values.
- **Same image tags**: the `taiga-back` fix of CVE-2026-84429 (Django 3.2 backport) and the `taiga-protected` image
  without gunicorn control socket are published under the same tags (`6.10.2`, `6.10.1`), and as
  `<version>-<YYYYMMDD>` tags of the builds. A node that already has the image keeps its copy with
  `pullPolicy: IfNotPresent`: set the dated tag of a build published after this release (with its repository, see
  [Images](#images)), or `pullPolicy: Always` and restart the pods.

### To 2026.11.6 (PostgreSQL 17.12, invitation tokens, nginx 1.30.8, gateway image)

- **PostgreSQL 17.11 → 17.12** (bundled `db`): a minor release, which starts on the existing data, without dump and
  restore. Its release notes list bugs that could leave wrong entries in GIN indexes (VACUUM, page deletion after an
  incomplete split), which Taiga uses for its text search. Rebuild the indexes once the new database pod runs; this
  does not block Taiga:

  ```bash
  kubectl exec -n taiga deploy/taiga-db -- reindexdb -U taiga --concurrently taiga
  ```

  Do the same on an external database when you update it to 17.12 or 18.7. If you take incremental backups
  (`pg_basebackup --incremental`), take a new full backup after the update: the release notes say that the older
  incremental ones cannot be trusted.
- **Invitations** (UnxWares `taiga-back` image, upstream fixes not released yet): project invitation tokens are now
  random, valid one week and accepted once. Invitations sent before the upgrade have no expiry date and are refused:
  resend the pending ones (project admin, Members). The backend adds the nullable column
  `projects_membership.token_expires_at` (migration `projects.0069_membership_token_expires_at`, the one of
  taiga-back main); the official 6.10 images ignore it.
- **Same image tags**: the security fixes of the `taiga-back` and `taiga-front` images (Django backports, nginx 1.30.8)
  are published under the same tags (`6.10.2`, `6.10.3`), and as `<version>-<YYYYMMDD>` tags of the builds. A node
  that already has the image keeps its copy with `pullPolicy: IfNotPresent`: set the dated tag of a build published
  after this release (with its repository, see [Images](#images)), or `pullPolicy: Always` and restart the pods.
- **RabbitMQ 4.4.0 → 4.4.1**: a maintenance release; the brokers restart on their volumes.
- **PostgreSQL 18** can be chosen for the bundled database (see
  [PostgreSQL 17 to 18](#postgresql-17-to-18-bundled-database-opt-in)); the default stays 17.
- The gateway and the `helm test` pod now run `docker.io/nginx/nginx-unprivileged:1.30.8-alpine-slim`. The official
  image moved from `docker.io/nginxinc/nginx-unprivileged`, which stopped receiving updates on 2026-10-23 and whose
  last stable build (`1.30.6-alpine-slim`, the previous default) has known critical and high vulnerabilities, fixed in
  nginx 1.30.7 and 1.30.8 and in the Alpine packages of the new builds. Same configuration layout, user (uid 101),
  port and modules: nothing to change in your values or in a custom `gateway.configMapName`.
- `gateway.image.repository` and `gateway.image.tag` are now empty by default (the chart fills them in). Values that
  set them keep exactly what they set: repository and tag set, unchanged; repository
  `docker.io/nginxinc/nginx-unprivileged` (or a mirror of it) without a tag, still `1.30.6-alpine-slim`; a tag
  without a repository, still `docker.io/nginxinc/nginx-unprivileged` with that tag. The release notes then print a
  warning. To move to the maintained image, set `gateway.image.repository: docker.io/nginx/nginx-unprivileged` with a
  tag published there (tags before 1.30.6 are not), or remove both values to follow the chart default.

### To 2026.11.2 (Celery beat in its own pod, Secret kept)

- The Celery beat scheduler moves to a new Deployment, `taiga-async-beat` (one replica, about 120 MiB of memory), and
  the async workers run without it: more than one worker no longer sends the periodic tasks (notification emails)
  more than once. `async.command` now defaults to empty, the chart's worker command. If your values still set it to
  `/taiga-back/docker/async_entrypoint.sh` (the former default) or pass `-B`, the chart refuses to render: remove
  `async.command`, and put extra Celery options in `async.extraArgs`.
- The chart Secret now has `helm.sh/resource-policy: keep`: `helm uninstall` leaves it, with the claims (see
  [Uninstalling](#uninstalling)). Nothing to do on upgrade.
- taiga-events now connects to `eventsRabbitmq.service.port` (it always used 5672 before, so a changed port broke the
  events), and events and protected restart when the chart Secret changes: they restart once during this upgrade.
- The async pods now also use `backend.imagePullSecrets`.
- NetworkPolicies are available and off by default (`networkPolicy.enabled`, see [NetworkPolicy](#networkpolicy)).

### To 2026.10.3 (UnxWares images)

The default images move to `ghcr.io/unxwares` (see [Images](#images)): same Taiga versions, plus the upstream
security fixes not released yet. One of them adds a nullable column (`users_user.token_expires_at`): the official
6.10 images keep working on the migrated database, and the next upstream release ships the same migration.

- The Taiga pods now run as non-root (uid 999, front 101) with a read-only root filesystem. The media files written
  by the official images already belong to uid 999: nothing to change on the volume.
- To keep the official images: `global.imageProvider: upstream`.
- `global.oidc.backend.overrideImage` and `global.oidc.frontend.overrideImage` now default to empty: the UnxWares
  images include the OIDC plugin, and the former `latest-oidc` images were Taiga 6.9. Remove them from your values
  unless you build your own OIDC images.
- If you set `podSecurityContext` or `securityContext` on the Taiga components, check them against the image
  provider: the UnxWares images need no capability, the official ones need `CHOWN`, `DAC_OVERRIDE`, `FOWNER`,
  `SETUID` and `SETGID`.

### To 2026.10.1 (Taiga 6.9 → 6.10)

Back up the database and the media volume first.

- **PostgreSQL 12 → 17 (bundled `db` only)**: a major version cannot start on the old data directory, and the data
  now lives in `PGDATA=/var/lib/postgresql/data/pgdata`. Taiga created an `array_agg_mult(anyarray)` aggregate that
  cannot be restored on PostgreSQL 14 or later ([taiga-back#54](https://github.com/taigaio/taiga-back/issues/54)):
  drop it, dump, upgrade, then restore.

  ```bash
  kubectl exec -n taiga deploy/taiga-db -- psql -U taiga -d taiga -c 'DROP AGGREGATE IF EXISTS array_agg_mult(anyarray);'
  kubectl exec -n taiga deploy/taiga-db -- pg_dump -U taiga -Fc taiga > taiga.dump
  # helm upgrade ..., wait for the new database pod, then:
  kubectl exec -i -n taiga deploy/taiga-db -- pg_restore -U taiga -d taiga --clean --if-exists --no-owner < taiga.dump
  kubectl rollout restart -n taiga deploy/taiga-backend deploy/taiga-async
  ```

  The previous release kept the bundled database without a volume by default: persistence is now enabled
  (`db.persistence`).
- **RabbitMQ 3.8 → 4.4**: brokers only hold transient task and event messages; they start fresh in a new `rabbitmq-4`
  sub-path of their volume. `erlangCookie` is ignored (RabbitMQ 4 generates the cookie in its data volume).
- **Secrets**: the former `changeme` defaults are gone. Empty values are generated once and kept; if you relied on
  the defaults, existing sessions are invalidated (new `global.secretKey`). Set the old values explicitly to keep them.
- **Static files**: `global.persistence.static` is removed; the gateway copies the static files from the backend image.
  The former `<release>-static` PVC can be deleted.
- **Media**: `global.persistence.media` is now enabled by default with `ReadWriteOnce`. Existing claims keep their
  access mode.
- **Gateway**: it listens on 8080 as uid 101. A custom `gateway.configMapName` must listen on 8080 too.
- **Telemetry** is now disabled by default (`global.telemetry.enabled`).

### PostgreSQL 17 to 18 (bundled database, opt-in)

PostgreSQL 18 cannot start on a PostgreSQL 17 data directory: the database moves with a dump and a restore, into a new
claim, so that the PostgreSQL 17 data stays as it was until you delete it. Writes made after the dump are lost: do it
when nobody uses Taiga. Names below assume a release `taiga` with the default `db.auth` user and database.

```bash
# 1. Dump the database and keep a copy of the chart Secret.
kubectl exec -n taiga deploy/taiga-db -- pg_dump -U taiga -Fc taiga > taiga.dump
kubectl get secret -n taiga taiga -o yaml > taiga-secret.yaml

# 2. A new claim for PostgreSQL 18 (add storageClassName if you set db.persistence.storageClass).
kubectl apply -n taiga -f - <<'EOF'
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: taiga-db-18
spec:
  accessModes: [ReadWriteOnce]
  resources:
    requests:
      storage: 8Gi
EOF

# 3. Upgrade with db.image.repository: ghcr.io/unxwares/postgres (or docker.io/library/postgres), db.image.tag:
#    18.7-alpine and db.persistence.existingClaim: taiga-db-18 in your values. The new database pod initializes an
#    empty PostgreSQL 18 database with the same user and password.
helm upgrade taiga unxwares/taiga --namespace taiga -f values.yaml
kubectl rollout status -n taiga deploy/taiga-db

# 4. Restore, then restart the pods that use the database.
kubectl exec -i -n taiga deploy/taiga-db -- pg_restore -U taiga -d taiga --clean --if-exists --no-owner < taiga.dump
kubectl rollout restart -n taiga deploy/taiga-backend deploy/taiga-async deploy/taiga-async-beat
```

To go back, remove these values and upgrade again: the database starts on the `taiga-db` claim, which still holds the
PostgreSQL 17 data of the dump. Once you no longer need it, delete that claim yourself
(`kubectl delete pvc -n taiga taiga-db`): the chart keeps it (`helm.sh/resource-policy: keep`).

## Troubleshooting

Start with the state of the release:

```bash
kubectl get pods,pvc -n taiga -l app.kubernetes.io/instance=taiga
kubectl describe pod -n taiga <pod>
kubectl get events -n taiga --sort-by=.lastTimestamp
kubectl logs -n taiga deploy/taiga-backend --previous   # last crash
```

- **`helm install` fails with an `execution error`**: the chart checks its values. `a database is required` or
  `not both`: enable exactly one of `externalDatabase.enabled` and `db.enabled`. `externalDatabase.password or
  externalDatabase.existingSecret is required`: give the external database password. OIDC errors: set
  `global.oidc.clientSecret` or `global.oidc.existingSecret`, and with `upstream` images both override images.
  `cannot be ReadWriteOncePod`: use ReadWriteOnce or ReadWriteMany for the media volume. `must not start a beat
  scheduler`: remove `async.command` (see [Upgrading](#to-2026112-celery-beat-in-its-own-pod-secret-kept)).
- **Pods stay `Pending`**: a claim is not bound (no default StorageClass: set the `storageClass` values), or, with a
  ReadWriteOnce media volume, the async and gateway pods wait for a backend pod and must fit on its node (`didn't
  match pod affinity rules` in the events).
- **The backend restarts or never becomes ready**: its log shows the database error (host, password, `sslmode`) or a
  migration still running. If migrations take longer than ten minutes, raise `backend.startupProbe.failureThreshold`.
- **`password authentication failed` after a reinstall** with the bundled database: the kept `taiga-db` claim still
  has the password it was created with, and the chart Secret that held it was deleted (or the release was installed
  under another name or namespace). Set `db.auth.password` to the old value (see [Uninstalling](#uninstalling)).
- **`ACCESS_REFUSED` in the backend, async or events logs**: a broker was initialized with another password (kept
  claim after a reinstall, or a changed password). Set the old password, or, since brokers only hold transient
  messages, recreate the broker's volume:

  ```bash
  kubectl delete pvc -n taiga data-taiga-async-rabbitmq-0 --wait=false
  kubectl delete pod -n taiga taiga-async-rabbitmq-0
  ```

- **Blank page, or API calls to the wrong address**: `global.domain`, `global.scheme` and `global.websocketsScheme`
  do not match the URL in the browser (the browser console shows the failing calls). Check what the front received:
  `kubectl exec -n taiga deploy/taiga-frontend -- env | grep TAIGA_`.
- **No live updates**: the websocket on `/events` fails (browser console). Use `wss` with `https`, make sure the
  Ingress or Gateway passes websockets and does not cut idle connections, and check
  `kubectl logs -n taiga deploy/taiga-events`.
- **`502`, `504` or timeouts at the Ingress after enabling `networkPolicy`**: `networkPolicy.ingressFrom` does not
  match your Ingress controller or Gateway pods (check the labels of their namespace and pods). A controller on the
  host network is seen with the node addresses: allow them with an `ipBlock`, or leave `ingressFrom` empty.
- **Uploads fail with `413`**: raise the body size of the Ingress controller and `gateway.clientMaxBodySize`.
- **`ImagePullBackOff` on a Taiga or PostgreSQL pod**: the tag does not exist in the repository in use. With
  `global.imageProvider: unxwares`, a tag set without `image.repository` selects `ghcr.io/unxwares/...`, which only
  has the releases UnxWares builds: set `global.imageProvider: upstream` for an official Taiga tag, or
  `db.image.repository: docker.io/library/postgres` for an official PostgreSQL tag (see
  [To 2026.11.8](#to-2026118-tags-pinned-without-a-repository-gunicorn-27)).
- **Attachments do not download**: `global.persistence.media` is disabled, or the signed URL expired (raise
  `protected.maxAge` for large files on slow links). Check `kubectl logs -n taiga deploy/taiga-protected` and the
  gateway log.
- **No email is sent**: `backend.email.backend` is still `console` (the emails are in the backend and async logs), or
  the SMTP server refuses the connection (error in the same logs).
- **OIDC login fails**: the endpoints are wrong (the defaults follow the Keycloak layout), the redirect URI registered
  in the provider does not match (an `http` URI behind TLS means `global.oidc.backend.useXForwardedHost` is missing),
  or the ID tokens are not signed with RS256. The backend log shows the error.

## Uninstalling

```bash
helm uninstall taiga --namespace taiga
```

Kept after the uninstall:

- the claims `taiga-media` and `taiga-db` and the chart Secret `taiga`, with the generated Django key and passwords
  (annotation `helm.sh/resource-policy: keep`);
- the broker claims `data-taiga-async-rabbitmq-0` and `data-taiga-events-rabbitmq-0` (Helm never deletes the claims
  of a StatefulSet);
- the claims and Secrets you created yourself (`existingClaim`, `existingSecret`).

A new `helm install` with the same release name in the same namespace takes the kept Secret over and reuses its
values, so it starts on the kept volumes with the passwords they were initialized with. To install elsewhere on a
copy of the data, read the values first and set them as `global.secretKey`, `db.auth.password`,
`asyncRabbitmq.auth.password` and `eventsRabbitmq.auth.password`:

```bash
for key in secret-key db-password async-rabbitmq-password events-rabbitmq-password; do
  printf '%s: ' "$key"; kubectl get secret -n taiga taiga -o jsonpath="{.data.$key}" | base64 -d; echo
done
```

To delete the data and the generated secrets for good (this cannot be undone):

```bash
kubectl delete pvc -n taiga taiga-media taiga-db data-taiga-async-rabbitmq-0 data-taiga-events-rabbitmq-0
kubectl delete secret -n taiga taiga
```

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| async.affinity | object | `{}` |  |
| async.autoscaling.enabled | bool | `false` |  |
| async.autoscaling.maxReplicas | int | `5` |  |
| async.autoscaling.minReplicas | int | `1` |  |
| async.autoscaling.targetCPUUtilizationPercentage | int | `80` |  |
| async.beat.resources | object | `{"limits":{"memory":"256Mi"},"requests":{"cpu":"10m","memory":"128Mi"}}` | Resources of the Celery beat scheduler (Deployment `<release>-async-beat`, one replica, `Recreate` strategy). It sends the periodic tasks (notification emails, token cleanup, telemetry when enabled) to the workers; it shares the other `async` values (image, environment, security contexts, scheduling). |
| async.command | list | `[]` | Command of the worker container. Empty: the Celery worker without the beat scheduler, 4 processes, log level INFO (`celery -A taiga.celery worker`, through `gosu taiga` with the `upstream` images). The image's `docker/async_entrypoint.sh` is refused: it starts a beat scheduler in every worker. |
| async.extraArgs | list | `[]` | Arguments added to the worker command, for example `["--concurrency", "2"]` (the last value of an option wins). |
| async.extraEnv | list | `[]` |  |
| async.extraEnvFrom | list | `[]` |  |
| async.extraVolumeMounts | list | `[]` |  |
| async.extraVolumes | list | `[]` |  |
| async.image.pullPolicy | string | `"IfNotPresent"` | Image pull policy. |
| async.image.repository | string | `""` | Async (Celery) image repository. Empty: `ghcr.io/unxwares/taiga-back` or `docker.io/taigaio/taiga-back`, from `global.imageProvider`. Set it whenever you set `tag`: a tag without it follows `global.imageProvider`, a meaning deprecated since 2026.11.8 (chart releases published from 2026-12-30 on give it the official image, see Deprecations in the README). |
| async.image.tag | string | `""` | Image tag. Empty: `6.10.2`. Set `repository` with it. |
| async.nodeSelector | object | `{}` |  |
| async.podAnnotations | object | `{}` |  |
| async.podLabels | object | `{}` |  |
| async.podSecurityContext | object | `{}` | Pod security context. Empty: `global.podSecurityContext`, else the defaults of `global.imageProvider` (see Security in the README). |
| async.replicaCount | int | `1` | Celery worker replicas. The beat scheduler runs in its own pod (`async.beat`), so the workers can be scaled without running the periodic tasks more than once. |
| async.resources | object | `{"limits":{"memory":"1Gi"},"requests":{"cpu":"50m","memory":"256Mi"}}` | Resources. |
| async.securityContext | object | `{}` | Container security context. Empty: `global.securityContext`, else the defaults of `global.imageProvider`. |
| async.tolerations | list | `[]` |  |
| asyncRabbitmq.affinity | object | `{}` |  |
| asyncRabbitmq.auth.erlangCookie | string | `""` | Deprecated: RabbitMQ 4 ignores the RABBITMQ_ERLANG_COOKIE variable; a cookie is generated in the data volume. |
| asyncRabbitmq.auth.existingSecret | string | `""` | Existing secret with the broker credentials. |
| asyncRabbitmq.auth.password | string | `""` | Broker password. Leave empty to generate one (kept across upgrades). |
| asyncRabbitmq.auth.secretKeys.erlangCookie | string | `"RABBITMQ_ERLANG_COOKIE"` |  |
| asyncRabbitmq.auth.secretKeys.password | string | `"RABBITMQ_PASS"` |  |
| asyncRabbitmq.auth.secretKeys.user | string | `"RABBITMQ_USER"` |  |
| asyncRabbitmq.auth.secretKeys.vhost | string | `"RABBITMQ_VHOST"` |  |
| asyncRabbitmq.auth.user | string | `"taiga"` | Broker user. |
| asyncRabbitmq.auth.vhost | string | `"taiga"` | Virtual host. |
| asyncRabbitmq.image.pullPolicy | string | `"IfNotPresent"` | Image pull policy. |
| asyncRabbitmq.image.repository | string | `"docker.io/library/rabbitmq"` | RabbitMQ image. |
| asyncRabbitmq.image.tag | string | `"4.4.1-management-alpine"` | Image tag. |
| asyncRabbitmq.nodeSelector | object | `{}` |  |
| asyncRabbitmq.persistence.accessMode | string | `"ReadWriteOnce"` | Access mode. |
| asyncRabbitmq.persistence.annotations | object | `{}` | PVC annotations. |
| asyncRabbitmq.persistence.enabled | bool | `true` | Persist the broker data. |
| asyncRabbitmq.persistence.existingClaim | string | `""` | Use an existing PVC. |
| asyncRabbitmq.persistence.size | string | `"5Gi"` | Volume size. |
| asyncRabbitmq.persistence.storageClass | string | `""` | Storage class. |
| asyncRabbitmq.podAnnotations | object | `{}` |  |
| asyncRabbitmq.podLabels | object | `{}` |  |
| asyncRabbitmq.podSecurityContext | object | `{"fsGroup":101,"fsGroupChangePolicy":"OnRootMismatch","runAsGroup":101,"runAsNonRoot":true,"runAsUser":100,"seccompProfile":{"type":"RuntimeDefault"}}` | Pod security context (rabbitmq alpine image user: uid 100, gid 101). |
| asyncRabbitmq.replicaCount | int | `1` | Async broker replicas (keep 1: the chart does not configure a RabbitMQ cluster). |
| asyncRabbitmq.resources | object | `{"limits":{"memory":"1Gi"},"requests":{"cpu":"50m","memory":"192Mi"}}` | Resources. |
| asyncRabbitmq.securityContext | object | `{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"readOnlyRootFilesystem":true}` | Container security context. |
| asyncRabbitmq.service.managementPort | int | `15672` |  |
| asyncRabbitmq.service.port | int | `5672` |  |
| asyncRabbitmq.service.type | string | `"ClusterIP"` |  |
| asyncRabbitmq.tolerations | list | `[]` |  |
| backend.affinity | object | `{}` |  |
| backend.autoscaling.enabled | bool | `false` |  |
| backend.autoscaling.maxReplicas | int | `5` |  |
| backend.autoscaling.minReplicas | int | `1` |  |
| backend.autoscaling.targetCPUUtilizationPercentage | int | `80` |  |
| backend.email.backend | string | `"console"` | Django email backend (`console` or `smtp`). |
| backend.email.defaultFrom | string | `"no-reply@taiga.example.com"` | Sender address. |
| backend.email.existingSecret | string | `""` | Existing secret with the SMTP credentials. |
| backend.email.host | string | `""` | SMTP host. |
| backend.email.password | string | `""` | SMTP password (stored in the chart secret). |
| backend.email.port | int | `25` | SMTP port. |
| backend.email.secretKeys.password | string | `"EMAIL_HOST_PASSWORD"` |  |
| backend.email.secretKeys.user | string | `"EMAIL_HOST_USER"` |  |
| backend.email.useSSL | bool | `false` | Use implicit TLS. |
| backend.email.useTLS | bool | `false` | Use STARTTLS. |
| backend.email.user | string | `""` | SMTP user. |
| backend.extraEnv | list | `[]` |  |
| backend.extraEnvFrom | list | `[]` |  |
| backend.extraVolumeMounts | list | `[]` | Extra volume mounts. |
| backend.extraVolumes | list | `[]` | Extra volumes. |
| backend.image.pullPolicy | string | `"IfNotPresent"` | Image pull policy. |
| backend.image.repository | string | `""` | Backend image repository. Empty: `ghcr.io/unxwares/taiga-back` or `docker.io/taigaio/taiga-back`, from `global.imageProvider`. Set it whenever you set `tag`: a tag without it follows `global.imageProvider`, a meaning deprecated since 2026.11.8 (chart releases published from 2026-12-30 on give it the official image, see Deprecations in the README). |
| backend.image.tag | string | `""` | Image tag. Empty: `6.10.2`. Set `repository` with it. |
| backend.imagePullSecrets | list | `[]` | Image pull secrets of the backend pod (replace `global.imagePullSecrets`). The async, async beat and gateway pods, which also run the backend image, get both lists. |
| backend.livenessProbe.httpGet.path | string | `"/api/v1/"` |  |
| backend.livenessProbe.httpGet.port | string | `"http"` |  |
| backend.nodeSelector | object | `{}` |  |
| backend.podAnnotations | object | `{}` |  |
| backend.podLabels | object | `{}` |  |
| backend.podSecurityContext | object | `{}` | Pod security context. Empty: `global.podSecurityContext`, else the defaults of `global.imageProvider` (see Security in the README). |
| backend.readinessProbe.httpGet.path | string | `"/api/v1/"` |  |
| backend.readinessProbe.httpGet.port | string | `"http"` |  |
| backend.replicaCount | int | `1` | Backend replicas. |
| backend.resources | object | `{"limits":{"memory":"1Gi"},"requests":{"cpu":"100m","memory":"384Mi"}}` | Resources. |
| backend.securityContext | object | `{}` | Container security context. Empty: `global.securityContext`, else the defaults of `global.imageProvider`. |
| backend.service.port | int | `8000` |  |
| backend.service.type | string | `"ClusterIP"` |  |
| backend.startupProbe | object | `{"failureThreshold":60,"httpGet":{"path":"/api/v1/","port":"http"},"periodSeconds":10}` | Startup probe (the first start runs the database migrations). |
| backend.tolerations | list | `[]` |  |
| db.affinity | object | `{}` |  |
| db.auth.database | string | `"taiga"` | Database name. |
| db.auth.existingSecret | string | `""` | Existing secret holding the user and password (overrides auth.user / auth.password). |
| db.auth.password | string | `""` | Database password. Leave empty to generate one (kept across upgrades). |
| db.auth.secretKeys.password | string | `"POSTGRES_PASSWORD"` |  |
| db.auth.secretKeys.user | string | `"POSTGRES_USER"` |  |
| db.auth.user | string | `"taiga"` | Database user. |
| db.enabled | bool | `false` | Deploy a bundled PostgreSQL (single pod, for small instances; prefer an operator-managed database in production). |
| db.healthcheck.enabled | bool | `true` | Enable the pg_isready probes. |
| db.healthcheck.interval | string | `"10s"` |  |
| db.healthcheck.retries | int | `5` |  |
| db.healthcheck.startPeriod | string | `"5s"` |  |
| db.healthcheck.timeout | string | `"5s"` |  |
| db.image.pullPolicy | string | `"IfNotPresent"` | Image pull policy. |
| db.image.repository | string | `""` | PostgreSQL image. Empty: `ghcr.io/unxwares/postgres` or `docker.io/library/postgres`, from `global.imageProvider`. Set it whenever you set `tag`: a tag without it follows `global.imageProvider`, a meaning deprecated since 2026.11.8 (chart releases published from 2026-12-30 on give it the official image, see Deprecations in the README). |
| db.image.tag | string | `""` | Image tag. Empty: `17.12-alpine` (PostgreSQL 17). PostgreSQL 18 (`18.7-alpine`) is opt-in: a new database, or the migration of the README (a major version cannot start on the data directory of the previous one). Set `repository` with it. |
| db.nodeSelector | object | `{}` |  |
| db.persistence.accessMode | string | `"ReadWriteOnce"` | Access mode. |
| db.persistence.annotations | object | `{}` | PVC annotations. |
| db.persistence.enabled | bool | `true` | Persist the bundled database. |
| db.persistence.existingClaim | string | `""` | Use an existing PVC. |
| db.persistence.size | string | `"8Gi"` | Volume size. |
| db.persistence.storageClass | string | `""` | Storage class. |
| db.podAnnotations | object | `{}` |  |
| db.podLabels | object | `{}` |  |
| db.podSecurityContext | object | `{"fsGroup":70,"fsGroupChangePolicy":"OnRootMismatch","runAsGroup":70,"runAsNonRoot":true,"runAsUser":70,"seccompProfile":{"type":"RuntimeDefault"}}` | Pod security context (postgres alpine image user: uid/gid 70). |
| db.resources | object | `{"limits":{"memory":"1Gi"},"requests":{"cpu":"50m","memory":"128Mi"}}` | Resources. |
| db.securityContext | object | `{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"readOnlyRootFilesystem":true}` | Container security context. |
| db.service.port | int | `5432` | Service port. |
| db.service.type | string | `"ClusterIP"` | Service type. |
| db.tolerations | list | `[]` |  |
| events.affinity | object | `{}` |  |
| events.extraEnv | list | `[]` |  |
| events.extraEnvFrom | list | `[]` |  |
| events.image.pullPolicy | string | `"IfNotPresent"` | Image pull policy. |
| events.image.repository | string | `""` | Events image repository. Empty: `ghcr.io/unxwares/taiga-events` or `docker.io/taigaio/taiga-events`, from `global.imageProvider`. Set it whenever you set `tag`: a tag without it follows `global.imageProvider`, a meaning deprecated since 2026.11.8 (chart releases published from 2026-12-30 on give it the official image, see Deprecations in the README). |
| events.image.tag | string | `""` | Image tag. Empty: `6.10.0`. Set `repository` with it. |
| events.livenessProbe | object | `{"httpGet":{"path":"/healthz","port":"health"}}` | Liveness probe (health endpoint on port 3023). |
| events.nodeSelector | object | `{}` |  |
| events.podAnnotations | object | `{}` |  |
| events.podLabels | object | `{}` |  |
| events.podSecurityContext | object | `{}` | Pod security context. Empty: `global.podSecurityContext`, else the defaults of `global.imageProvider` (see Security in the README). |
| events.readinessProbe | object | `{"httpGet":{"path":"/healthz","port":"health"}}` | Readiness probe. |
| events.replicaCount | int | `1` | Events (websockets) replicas. |
| events.resources | object | `{"limits":{"memory":"512Mi"},"requests":{"cpu":"20m","memory":"96Mi"}}` | Resources. |
| events.securityContext | object | `{}` | Container security context. Empty: `global.securityContext`, else the defaults of `global.imageProvider`. |
| events.service.port | int | `8888` |  |
| events.service.type | string | `"ClusterIP"` |  |
| events.tolerations | list | `[]` |  |
| eventsRabbitmq.affinity | object | `{}` |  |
| eventsRabbitmq.auth.erlangCookie | string | `""` | Deprecated: RabbitMQ 4 ignores the RABBITMQ_ERLANG_COOKIE variable; a cookie is generated in the data volume. |
| eventsRabbitmq.auth.existingSecret | string | `""` | Existing secret with the broker credentials. |
| eventsRabbitmq.auth.password | string | `""` | Broker password. Leave empty to generate one (kept across upgrades). |
| eventsRabbitmq.auth.secretKeys.erlangCookie | string | `"RABBITMQ_ERLANG_COOKIE"` |  |
| eventsRabbitmq.auth.secretKeys.password | string | `"RABBITMQ_PASS"` |  |
| eventsRabbitmq.auth.secretKeys.user | string | `"RABBITMQ_USER"` |  |
| eventsRabbitmq.auth.secretKeys.vhost | string | `"RABBITMQ_VHOST"` |  |
| eventsRabbitmq.auth.user | string | `"taiga"` | Broker user. |
| eventsRabbitmq.auth.vhost | string | `"taiga"` | Virtual host (used by backend, async and events). |
| eventsRabbitmq.image.pullPolicy | string | `"IfNotPresent"` | Image pull policy. |
| eventsRabbitmq.image.repository | string | `"docker.io/library/rabbitmq"` | RabbitMQ image. |
| eventsRabbitmq.image.tag | string | `"4.4.1-management-alpine"` | Image tag. |
| eventsRabbitmq.nodeSelector | object | `{}` |  |
| eventsRabbitmq.persistence.accessMode | string | `"ReadWriteOnce"` | Access mode. |
| eventsRabbitmq.persistence.annotations | object | `{}` | PVC annotations. |
| eventsRabbitmq.persistence.enabled | bool | `true` | Persist the broker data. |
| eventsRabbitmq.persistence.existingClaim | string | `""` | Use an existing PVC. |
| eventsRabbitmq.persistence.size | string | `"5Gi"` | Volume size. |
| eventsRabbitmq.persistence.storageClass | string | `""` | Storage class. |
| eventsRabbitmq.podAnnotations | object | `{}` |  |
| eventsRabbitmq.podLabels | object | `{}` |  |
| eventsRabbitmq.podSecurityContext | object | `{"fsGroup":101,"fsGroupChangePolicy":"OnRootMismatch","runAsGroup":101,"runAsNonRoot":true,"runAsUser":100,"seccompProfile":{"type":"RuntimeDefault"}}` | Pod security context (rabbitmq alpine image user: uid 100, gid 101). |
| eventsRabbitmq.replicaCount | int | `1` | Events broker replicas (keep 1). |
| eventsRabbitmq.resources | object | `{"limits":{"memory":"1Gi"},"requests":{"cpu":"50m","memory":"192Mi"}}` | Resources. |
| eventsRabbitmq.securityContext | object | `{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"readOnlyRootFilesystem":true}` | Container security context. |
| eventsRabbitmq.service.managementPort | int | `15672` |  |
| eventsRabbitmq.service.port | int | `5672` |  |
| eventsRabbitmq.service.type | string | `"ClusterIP"` |  |
| eventsRabbitmq.tolerations | list | `[]` |  |
| externalDatabase.database | string | `"postgres"` | Database name. |
| externalDatabase.enabled | bool | `true` | Use an external PostgreSQL database (set `db.enabled` and disable this to use the bundled one). |
| externalDatabase.existingSecret | string | `""` | Existing secret holding the connection settings (host, port, database, user, password). |
| externalDatabase.host | string | `"127.0.0.1"` | Database host. |
| externalDatabase.password | string | `""` | Database password (stored in the chart secret). Required unless `existingSecret` is set. |
| externalDatabase.port | int | `5432` | Database port. |
| externalDatabase.secretKeys.database | string | `"database-name"` |  |
| externalDatabase.secretKeys.host | string | `"database-host"` |  |
| externalDatabase.secretKeys.password | string | `"database-password"` |  |
| externalDatabase.secretKeys.port | string | `"database-port"` |  |
| externalDatabase.secretKeys.username | string | `"database-username"` |  |
| externalDatabase.sslmode | string | `"prefer"` | libpq sslmode (`disable`, `require`, `verify-full`...). |
| externalDatabase.username | string | `"user"` | Database user. |
| frontend.affinity | object | `{}` |  |
| frontend.autoscaling.enabled | bool | `false` |  |
| frontend.autoscaling.maxReplicas | int | `5` |  |
| frontend.autoscaling.minReplicas | int | `1` |  |
| frontend.autoscaling.targetCPUUtilizationPercentage | int | `80` |  |
| frontend.extraEnv | list | `[]` |  |
| frontend.extraEnvFrom | list | `[]` |  |
| frontend.extraVolumeMounts | list | `[]` |  |
| frontend.extraVolumes | list | `[]` |  |
| frontend.image.pullPolicy | string | `"IfNotPresent"` | Image pull policy. |
| frontend.image.repository | string | `""` | Frontend image repository. Empty: `ghcr.io/unxwares/taiga-front` or `docker.io/taigaio/taiga-front`, from `global.imageProvider`. Set it whenever you set `tag`: a tag without it follows `global.imageProvider`, a meaning deprecated since 2026.11.8 (chart releases published from 2026-12-30 on give it the official image, see Deprecations in the README). |
| frontend.image.tag | string | `""` | Image tag. Empty: `6.10.3`. Set `repository` with it. |
| frontend.imagePullSecrets | list | `[]` | Image pull secrets (defaults to global.imagePullSecrets). |
| frontend.livenessProbe.httpGet.path | string | `"/"` |  |
| frontend.livenessProbe.httpGet.port | string | `"http"` |  |
| frontend.nodeSelector | object | `{}` |  |
| frontend.podAnnotations | object | `{}` |  |
| frontend.podLabels | object | `{}` |  |
| frontend.podSecurityContext | object | `{}` | Pod security context. Empty: `global.podSecurityContext`, else the defaults of `global.imageProvider` (see Security in the README). |
| frontend.readinessProbe.httpGet.path | string | `"/"` |  |
| frontend.readinessProbe.httpGet.port | string | `"http"` |  |
| frontend.replicaCount | int | `1` | Frontend replicas. |
| frontend.resources | object | `{"limits":{"memory":"128Mi"},"requests":{"cpu":"10m","memory":"32Mi"}}` | Resources. |
| frontend.securityContext | object | `{}` | Container security context. Empty: `global.securityContext`, else the defaults of `global.imageProvider`. |
| frontend.service.port | int | `80` |  |
| frontend.service.type | string | `"ClusterIP"` |  |
| frontend.tolerations | list | `[]` |  |
| gateway.affinity | object | `{}` |  |
| gateway.clientMaxBodySize | string | `"100M"` | Maximum upload size. |
| gateway.configMapName | string | `""` | Existing ConfigMap with a custom `default.conf`. |
| gateway.extraVolumeMounts | list | `[]` |  |
| gateway.extraVolumes | list | `[]` |  |
| gateway.image.pullPolicy | string | `"IfNotPresent"` | Image pull policy. |
| gateway.image.repository | string | `""` | Gateway image (unprivileged nginx, listens on 8080), the same with both `global.imageProvider` values. Empty: `docker.io/nginx/nginx-unprivileged`, the official image. When `tag` is set without it: `docker.io/nginxinc/nginx-unprivileged`, as in the releases before 2026.11.6, a repository that stopped receiving updates on 2026-10-23. Set the repository whenever you set the tag. |
| gateway.image.tag | string | `""` | Image tag (nginx stable branch). Empty: `1.30.8-alpine-slim`, or `1.30.6-alpine-slim` (its last stable build) for a repository ending in `nginxinc/nginx-unprivileged`. |
| gateway.livenessProbe.httpGet.path | string | `"/"` |  |
| gateway.livenessProbe.httpGet.port | string | `"http"` |  |
| gateway.nodeSelector | object | `{}` |  |
| gateway.podAnnotations | object | `{}` |  |
| gateway.podLabels | object | `{}` |  |
| gateway.podSecurityContext | object | `{"runAsGroup":101,"runAsNonRoot":true,"runAsUser":101,"seccompProfile":{"type":"RuntimeDefault"}}` | Pod security context (nginx-unprivileged runs as uid 101). |
| gateway.readinessProbe.httpGet.path | string | `"/"` |  |
| gateway.readinessProbe.httpGet.port | string | `"http"` |  |
| gateway.replicaCount | int | `1` | Gateway (nginx reverse proxy) replicas. |
| gateway.resources | object | `{"limits":{"memory":"128Mi"},"requests":{"cpu":"10m","memory":"32Mi"}}` | Resources. |
| gateway.securityContext | object | `{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"readOnlyRootFilesystem":true}` | Container security context. |
| gateway.service.port | int | `80` |  |
| gateway.service.type | string | `"ClusterIP"` |  |
| gateway.tolerations | list | `[]` |  |
| global.defaultProbes.liveness.failureThreshold | int | `3` |  |
| global.defaultProbes.liveness.initialDelaySeconds | int | `10` |  |
| global.defaultProbes.liveness.periodSeconds | int | `30` |  |
| global.defaultProbes.liveness.timeoutSeconds | int | `5` |  |
| global.defaultProbes.readiness.failureThreshold | int | `3` |  |
| global.defaultProbes.readiness.initialDelaySeconds | int | `5` |  |
| global.defaultProbes.readiness.periodSeconds | int | `10` |  |
| global.defaultProbes.readiness.timeoutSeconds | int | `3` |  |
| global.domain | string | `"taiga.example.com"` | Public domain of Taiga. |
| global.existingSecret | string | `""` | Existing secret used for every service. It must expose all the keys referenced in `secretKeys` (plus POSTGRES_USER/POSTGRES_PASSWORD and RABBITMQ_USER/RABBITMQ_PASS when the bundled services use it). |
| global.extraEnv | list | `[]` | Extra environment variables for every Taiga service. |
| global.extraEnvFrom | list | `[]` | Extra envFrom sources for every Taiga service. |
| global.imageProvider | string | `"unxwares"` | Images used by the components that leave `image.repository` empty. `unxwares`: `ghcr.io/unxwares` images rebuilt every week from the upstream sources on current Alpine bases, with the upstream security fixes not released yet, running as a non-root user with a read-only root filesystem, OIDC plugin built in (https://github.com/UnxWares/helm/tree/main/images). `upstream`: the official `docker.io/taigaio` images and `docker.io/library/postgres`, which start as root and drop privileges. |
| global.imagePullSecrets | list | `[]` | Image pull secrets for every pod. |
| global.oidc.backend.overrideImage.digest | string | `""` | Image digest (takes precedence over the tag). |
| global.oidc.backend.overrideImage.name | string | `""` | Image replacing the backend (also used by async) image when OIDC is enabled (only needed with `upstream` images). |
| global.oidc.backend.overrideImage.tag | string | `""` | Image tag. |
| global.oidc.backend.useXForwardedHost | bool | `false` | Enable if running behind reverse proxy with TLS termination. |
| global.oidc.clientId | string | `""` | OIDC client ID. |
| global.oidc.clientSecret | string | `""` | OIDC client secret (stored in the chart secret; ignored with `existingSecret`). |
| global.oidc.enabled | bool | `false` | Enable OIDC login. The plugin is built into the UnxWares images; with `upstream` images, set OIDC-enabled images in `global.oidc.frontend.overrideImage` and `global.oidc.backend.overrideImage`. |
| global.oidc.endpoints.authorization | string | `""` | Authorization endpoint. Empty: `<issuer>/protocol/openid-connect/auth`. |
| global.oidc.endpoints.jwks | string | `""` | JWKS endpoint. Empty: `<issuer>/protocol/openid-connect/certs`. |
| global.oidc.endpoints.token | string | `""` | Token endpoint. Empty: `<issuer>/protocol/openid-connect/token`. |
| global.oidc.endpoints.userinfo | string | `""` | Userinfo endpoint. Empty: `<issuer>/protocol/openid-connect/userinfo`. |
| global.oidc.existingSecret | string | `""` | Existing secret with the client ID and secret. |
| global.oidc.frontend.buttonText | string | `"Login with SSO"` | Text of the SSO button. |
| global.oidc.frontend.enableDefaultLogin | bool | `true` | Keep the username/password login form. |
| global.oidc.frontend.overrideImage.digest | string | `""` | Image digest (takes precedence over the tag). |
| global.oidc.frontend.overrideImage.name | string | `""` | Image replacing the frontend image when OIDC is enabled (only needed with `upstream` images). |
| global.oidc.frontend.overrideImage.tag | string | `""` | Image tag. |
| global.oidc.issuer | string | `""` | OIDC issuer URL. |
| global.oidc.scopes | string | `"openid profile email"` | OIDC scopes. |
| global.oidc.secretKeys.clientId | string | `"oidc-client-id"` |  |
| global.oidc.secretKeys.clientSecret | string | `"oidc-client-secret"` |  |
| global.persistence.media.accessMode | string | `"ReadWriteOnce"` | Access mode. With ReadWriteOnce, backend, async and gateway are scheduled on the same node (pod affinity added by the chart); use ReadWriteMany to spread them. An existing claim keeps its original mode. |
| global.persistence.media.annotations | object | `{}` | PVC annotations. |
| global.persistence.media.enabled | bool | `true` | Persist uploaded attachments and exports, shared by backend, async and gateway. Without it, attachments cannot be downloaded and are lost when the backend pod restarts. |
| global.persistence.media.existingClaim | string | `""` | Use an existing PVC. |
| global.persistence.media.size | string | `"5Gi"` | Volume size. |
| global.persistence.media.storageClass | string | `""` | Storage class. |
| global.pod.affinity | object | `{}` | Default affinity for every pod. |
| global.pod.nodeSelector | object | `{}` | Default node selector for every pod. |
| global.pod.tolerations | list | `[]` | Default tolerations for every pod. |
| global.podSecurityContext | object | `{}` | Pod security context of the components whose `podSecurityContext` is empty: by default the Taiga components (backend, async, async beat, events, front, protected). The gateway, brokers and bundled database have their own defaults and use this one only when theirs is set to null or `{}`. |
| global.resources | object | `{}` | Resources of the components whose `resources` is null or empty. Every component has its own defaults, so set `<component>.resources: null` to use this one. |
| global.scheme | string | `"https"` | Public URL scheme (`http` or `https`). |
| global.secretKey | string | `""` | Django secret key shared by back, async, events and protected. Leave empty to generate one (kept across upgrades). |
| global.secretKeys.secretKey | string | `"SECRET_KEY"` | Key of the Django secret key in `existingSecret`. |
| global.securityContext | object | `{}` | Container security context of the components whose `securityContext` is empty (same rule as `podSecurityContext`). |
| global.serviceAccount.annotations | object | `{}` | Service account annotations. |
| global.serviceAccount.automount | bool | `false` | Taiga never talks to the Kubernetes API: the token is not mounted. |
| global.serviceAccount.create | bool | `true` | Create a dedicated service account. |
| global.serviceAccount.name | string | `""` | Service account name (generated when empty). |
| global.subPath | string | `""` | Sub-path when Taiga is not served at the root of the domain (for example `/taiga`). It is passed to the backend, front and protected containers and used as the HTTPRoute path prefix, but the built-in gateway configuration serves Taiga at the root: a sub-path also needs your own `gateway.configMapName`. |
| global.telemetry.enabled | bool | `false` | Send anonymous usage telemetry to Taiga. |
| global.websocketsScheme | string | `"wss"` | Websocket scheme (`ws` or `wss`). |
| httpRoute.annotations | object | `{}` | HTTPRoute annotations. |
| httpRoute.enabled | bool | `false` | Expose Taiga through a Gateway API HTTPRoute (to the gateway service). |
| httpRoute.hostnames | list | `[]` | Hostnames (defaults to global.domain when empty). |
| httpRoute.parentRefs | list | `[{"name":"gateway","sectionName":"http"}]` | Gateways this route is attached to. |
| ingress.annotations | object | `{}` | Ingress annotations (websockets must be allowed on /events; raise the body size for uploads). |
| ingress.className | string | `""` | Ingress class name. |
| ingress.enabled | bool | `false` | Expose Taiga through an Ingress (to the gateway). |
| ingress.hosts | list | `[{"host":"taiga.example.com","paths":[{"path":"/","pathType":"Prefix"}]}]` | Ingress hosts. |
| ingress.tls | list | `[]` | Ingress TLS. |
| networkPolicy.enabled | bool | `false` | Create NetworkPolicies (ingress only, egress stays open): the gateway accepts `networkPolicy.ingressFrom` on its port; front, backend, protected and events accept the gateway only; the brokers accept the Taiga components that use them, the bundled database the backend and the workers; the workers and the beat accept nothing. Needs a network plugin that enforces NetworkPolicies. |
| networkPolicy.ingressFrom | list | `[]` | Peers allowed to reach the gateway (for example your Ingress controller or Gateway). Empty allows any source on the gateway port; pods of this release (`helm test`) are always allowed. |
| protected.affinity | object | `{}` |  |
| protected.extraEnv | list | `[]` |  |
| protected.extraEnvFrom | list | `[]` |  |
| protected.image.pullPolicy | string | `"IfNotPresent"` | Image pull policy. |
| protected.image.repository | string | `""` | Protected image repository. Empty: `ghcr.io/unxwares/taiga-protected` or `docker.io/taigaio/taiga-protected`, from `global.imageProvider`. Set it whenever you set `tag`: a tag without it follows `global.imageProvider`, a meaning deprecated since 2026.11.8 (chart releases published from 2026-12-30 on give it the official image, see Deprecations in the README). |
| protected.image.tag | string | `""` | Image tag. Empty: `6.10.1`. Set `repository` with it. |
| protected.livenessProbe | object | `{"tcpSocket":{"port":"http"}}` | Liveness probe. |
| protected.maxAge | int | `360` | Validity of signed attachment URLs (seconds). |
| protected.nodeSelector | object | `{}` |  |
| protected.podAnnotations | object | `{}` |  |
| protected.podLabels | object | `{}` |  |
| protected.podSecurityContext | object | `{}` | Pod security context. Empty: `global.podSecurityContext`, else the defaults of `global.imageProvider` (see Security in the README). |
| protected.readinessProbe | object | `{"tcpSocket":{"port":"http"}}` | Readiness probe. |
| protected.replicaCount | int | `1` | Protected (signed attachment URLs) replicas. |
| protected.resources | object | `{"limits":{"memory":"512Mi"},"requests":{"cpu":"20m","memory":"128Mi"}}` | Resources. |
| protected.securityContext | object | `{}` | Container security context. Empty: `global.securityContext`, else the defaults of `global.imageProvider`. |
| protected.service.port | int | `8003` |  |
| protected.service.type | string | `"ClusterIP"` |  |
| protected.tolerations | list | `[]` |  |

## License

The chart is released under the MIT license. Taiga is licensed under the MPL-2.0.
