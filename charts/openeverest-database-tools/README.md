# OpenEverest Database Tools Helm Chart

![Version: 2026.11.8](https://img.shields.io/badge/Version-2026.11.8-informational?style=flat-square) ![Type: application](https://img.shields.io/badge/Type-application-informational?style=flat-square) ![AppVersion: 1.17.1](https://img.shields.io/badge/AppVersion-1.17.1-informational?style=flat-square)
[![UWOSC: maintained](https://helm.unxwares.studio/assets/uwosc/mini-maintained.svg)](https://helm.unxwares.studio/#open-source)

Database initialization Jobs for [OpenEverest](https://openeverest.io) by UnxWares. Each Job waits until an
OpenEverest `DatabaseCluster` is ready, then creates databases, users and grants and runs your init scripts on
PostgreSQL, MySQL (Percona XtraDB Cluster) or MongoDB (Percona Server for MongoDB).

## Features

- **PostgreSQL, MySQL and MongoDB**: one Job per entry, any number of entries per engine.
- **Waits for the cluster**: `kubectl wait` init containers block until the `DatabaseCluster` exists and reports
  `status.status: ready`, then the client retries until the admin user can log in.
- **Idempotent**: databases and users are created when missing, grants are re-applied and user passwords are
  re-synced from their Secret. Running a Job twice is harmless.
- **Small, patched images**: the UnxWares images (`psql`, `mysql` and `mongosh` alone, and kubectl built with current
  Go modules; distroless or Alpine, rebuilt twice a week, signed, see
  [images/](https://github.com/UnxWares/helm/tree/main/images)); nothing is installed when the Job starts, every
  image is scanned by Artifact Hub.
- **Tested end to end**: in CI, the Jobs run against real PostgreSQL, MySQL and MongoDB servers, then the
  application users log in and their rights and the init scripts are checked, before and after a password rotation.
- **Injection-safe**: usernames and passwords stay in Secrets and environment variables, never in SQL or
  JavaScript text. Database, collection, role and privilege names are validated when rendering.
- **Least privilege**: a dedicated ServiceAccount that can only read DatabaseClusters, its token mounted only into
  the wait containers; non-root (uid 65532), read-only root filesystem, every capability dropped, seccomp `RuntimeDefault`.
- **Upgrade-friendly**: Job names carry a hash of their settings, so `helm upgrade` never hits the immutable Job
  spec and a changed Job runs again. Argo CD hook annotations are added by default.

## Requirements

Kubernetes: `>=1.27.0-0`

- OpenEverest 1.x (tested with 1.17.1): the Jobs wait on
  `databaseclusters.everest.percona.com` (API `v1alpha1`).
- The Jobs, their ConfigMaps and RBAC are created in `global.namespace` (default `everest-databases`), which must
  be a [namespace managed by OpenEverest](https://openeverest.io/documentation/current/administer/manage_namespaces.html)
  holding the DatabaseClusters and their credential Secrets. Leave it empty to use the release namespace.
- The nodes must be able to pull from `ghcr.io` (or your mirror, see `image.*`), on amd64 or arm64; from
  `registry.k8s.io` too if you run the official kubectl image.

## Installation

```bash
helm repo add unxwares https://helm.unxwares.studio
helm repo update
helm install db-tools unxwares/openeverest-database-tools \
  --namespace everest-databases \
  --set global.namespace=everest-databases \
  -f my-databases.yaml
```

Packages are signed with the UnxWares Helm Charts key (`7902 E52E A435 EF27 C643  2E53 78D6 B532 C599 DA9B`):

```bash
curl -fsSL https://helm.unxwares.studio/pgp-public-key.asc | gpg --import
gpg --export 7902E52EA435EF27C6432E5378D6B532C599DA9B > ~/.gnupg/unxwares-helm.gpg
helm install db-tools unxwares/openeverest-database-tools --namespace everest-databases \
  --verify --keyring ~/.gnupg/unxwares-helm.gpg -f my-databases.yaml
```

The chart deploys nothing long-running: once the Jobs succeed, check their logs (see [Troubleshooting](#troubleshooting)).

## Architecture

| Resource | Name | Purpose |
|---|---|---|
| Job, one per entry | `<name>-<hash>` | Waits for the DatabaseCluster, then runs the client. The hash covers the entry's settings. |
| ConfigMap, one per entry | `<name>-<hash>` | The generated SQL or JavaScript and your init scripts. No credentials. |
| ServiceAccount | `<release>-openeverest-database-tools` | Identity of the Jobs (`rbac.create`), or `rbac.serviceAccountName`. |
| Role and RoleBinding | `<release>-openeverest-database-tools` | `get`, `list` and `watch` on `databaseclusters.everest.percona.com`, nothing else. |

All of them are created in `global.namespace`. Each Job pod has:

- two init containers, `wait-cluster-created` and `wait-cluster-ready` (kubectl), the only ones with the API token,
  through a projected volume;
- the client container (`init-postgresql`, `init-mariadb` or `init-mongodb`) with the ConfigMap on `/scripts` and an
  in-memory `emptyDir` on `/tmp` (its `HOME`).

### How a Job runs

For every entry of `databases.postgresql`, `databases.mysql` and `databases.mongodb` the chart renders a
ConfigMap (the generated SQL/JavaScript and your init scripts) and a Job named `<name>-<hash>`:

1. `wait-cluster-created` and `wait-cluster-ready` (kubectl) wait up to `waitTimeoutSeconds` each for the
   DatabaseCluster to exist, then to be `ready`. Disable them with `waitForCluster: false`.
2. The client container retries the admin login for up to `connectTimeoutSeconds`, then:
   creates the `databases`, creates or updates every user of `users` with its grants, creates the MongoDB
   `collections`, and runs each entry of `initScripts` in order.

The admin credentials come from `adminCredentialsSecret`; each user comes from its own `credentialsSecret`
(keys `username` and `password` by default).

## Images

| Engine | Default image | Alternative |
|---|---|---|
| PostgreSQL | `ghcr.io/unxwares/postgresql-client:18` (psql of the latest PostgreSQL 18 release) | `docker.io/library/postgres:<version>-alpine` |
| MySQL | `ghcr.io/unxwares/mysql-client:8.4` (Oracle MySQL client of the latest 8.4 release) | `docker.io/library/mysql:8.4.x` |
| MongoDB | `ghcr.io/unxwares/mongosh:<version>` (official mongosh release) | `docker.io/library/mongo:<version>` |
| Wait containers | `ghcr.io/unxwares/kubectl:<version>` (kubectl of the Kubernetes release, built with current Go modules, distroless) | `registry.k8s.io/kubectl:<version>` |

The UnxWares images hold the client alone instead of a whole database server image, run as uid 65532 and are rebuilt
twice a week on current bases, signed with cosign (sources and verification command in
[images/](https://github.com/UnxWares/helm/tree/main/images)). The mongosh image keeps the SBOM of the release, so
scanners also see the dependencies mongosh bundles. The kubectl image is built from the sources of the Kubernetes
release with the Go module updates that the official image only gets with the next Kubernetes release; it has the
same entrypoint (`/bin/kubectl`) and tags (`v1.37.3`). Known vulnerabilities are tracked daily in the
[CVE watch](https://github.com/UnxWares/helm/issues?q=is%3Aissue+is%3Aopen+label%3Acve-watch) issue.

`image.kubectl.repository` and `image.kubectl.tag` are empty by default: `ghcr.io/unxwares/kubectl` and the
Kubernetes release the chart is tested with. Set the repository to `registry.k8s.io/kubectl` to run the official
image. Values written for the releases before 2026.11.7, when the official image was the default, keep it: an
`image.kubectl` that sets a `tag` or a `digest` without a `repository` runs `registry.k8s.io/kubectl` (the release
notes say so). To pin the UnxWares image by digest, set its repository too.

Each image is a `{repository, tag, digest}` object; the digest takes precedence over the tag. An entry can override
its engine image with `image`; an entry that sets its own `repository` or `tag` without a `digest` does not inherit
the digest of the engine image:

```yaml
image:
  postgresql:
    repository: docker.io/library/postgres
    tag: 18.7-alpine
  mysql:
    digest: sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
```

## Configuration

### Entries

Keys of each entry of `databases.postgresql`, `databases.mysql` and `databases.mongodb`:

| Key | Engines | Default | Description |
|-----|---------|---------|-------------|
| `name` | all | required | Job name (DNS label). The Job and its ConfigMap are named `<name>-<hash>`. |
| `clusterName` | all | required | Name of the OpenEverest `DatabaseCluster` to wait for. |
| `adminCredentialsSecret` | all | required | Secret with the admin credentials (`credentialsSecret` is accepted as an alias). |
| `hostKey` | all | `pgbouncer-host` / `host` / `host` | Key of the host in the admin Secret. |
| `host` | all | | Literal host, takes precedence over `hostKey` (e.g. `my-mysql-haproxy`). |
| `port` | all | `5432` / `3306` / `27017` | Port. |
| `userKey` | all | `user` | Key of the admin username in the admin Secret. |
| `adminUser` | all | | Literal admin username, takes precedence over `userKey` (e.g. `root`). |
| `passwordKey` | all | `password` | Key of the admin password in the admin Secret. |
| `databases` | all | `[]` | Databases to create (letters, digits, `_`, `-`). |
| `users[].credentialsSecret` | all | required | Secret holding the user credentials. |
| `users[].usernameKey` / `users[].passwordKey` | all | `username` / `password` | Keys in that Secret. |
| `users[].databases` | all | `[]` | Databases the user gets access to (PostgreSQL: owner; MySQL: grants; MongoDB: roles). |
| `users[].privileges` | MySQL | `[ALL PRIVILEGES]` | Privileges granted on each database. |
| `users[].roles` | MongoDB | `[readWrite]` | Roles granted on each database. |
| `initScripts` | all | `[]` | SQL (PostgreSQL, MySQL) or mongosh JavaScript run in order, after users and grants. |
| `initScriptsDatabase` | all | admin database / none / first database | Database the init scripts run in. |
| `sslMode` | PostgreSQL, MySQL | `require` / `PREFERRED` | libpq `sslmode` or MySQL `--ssl-mode`. |
| `adminDatabase` | PostgreSQL | `postgres` | Database the admin connects to. |
| `authDatabase` | MongoDB | `admin` | Authentication database of the admin user. |
| `uriOptions` | MongoDB | | Extra connection string options, e.g. `replicaSet=rs0&tls=true`. |
| `collections[]` | MongoDB | `[]` | `name` + `database` of collections to create. |
| `image` | all | `image.<engine>` | Client image: full reference string or `{repository, tag, digest}`. |
| `env`, `extraEnv` | all | `[]` | Extra environment variables of the client container. |
| `resources` | all | `resources` | Resources of every container of the Job. |
| `labels`, `annotations`, `podAnnotations` | all | `{}` | Extra Job labels (also on the pod), Job annotations and pod annotations. |
| `ttlSecondsAfterFinished`, `backoffLimit`, `restartPolicy`, `activeDeadlineSeconds` | all | `global.*` | Job settings. |
| `waitForCluster`, `waitTimeoutSeconds`, `connectTimeoutSeconds`, `updateUserPasswords` | all | `global.*` | Wait, connection and password settings. |

### Global settings

`global.*` sets the defaults of every entry: `namespace` (where the Jobs, ConfigMaps and RBAC go), `ttlSecondsAfterFinished`
(180 s; `null` keeps finished Jobs), `backoffLimit` (5), `restartPolicy` (`OnFailure`), `activeDeadlineSeconds`,
`waitForCluster`, `waitTimeoutSeconds` (300 s per wait step), `connectTimeoutSeconds` (120 s of login retries) and
`updateUserPasswords` (reset existing users to the password of their Secret).

### RBAC

With `rbac.create: true` (default) the chart creates the ServiceAccount, Role and RoleBinding above. With
`rbac.create: false`, set `rbac.serviceAccountName` to an account that can `get`, `list` and `watch`
`databaseclusters.everest.percona.com` in `global.namespace`, or set `global.waitForCluster: false`.

### Resources and scheduling

`resources` applies to every container (10m CPU and 64 Mi requested, 512 Mi memory limit), and an entry can override
it. `nodeSelector`, `tolerations`, `affinity`, `priorityClassName` and `imagePullSecrets` apply to every Job pod;
`labels`, `annotations`, `podAnnotations` and `extraEnv` add to all of them.

### Argo CD

With `global.argocd.enabled` (default), the Jobs carry `argocd.argoproj.io/hook: Sync`,
`hook-delete-policy: HookSucceeded` and `sync-options: Replace=true`: Argo CD runs them on every sync and deletes
them once they succeed. Set `global.argocd.enabled: false` to manage them as plain resources.

Without Argo CD, Helm keeps the Jobs as release resources: an unchanged Job keeps its name (`helm upgrade`
recreates it, and it runs again, once `ttlSecondsAfterFinished` has deleted it), a changed one gets a new name and
runs again. Either way the Job spec is never patched, so upgrades cannot fail on its immutability.

## Examples

### PostgreSQL

OpenEverest stores the `postgres` superuser in `everest-secrets-<cluster>` with the keys the chart expects
by default (`pgbouncer-host`, `user`, `password`).

```yaml
databases:
  postgresql:
    - name: laravel-db-init
      clusterName: my-pg
      adminCredentialsSecret: everest-secrets-my-pg
      databases:
        - laravel-app
      users:
        - credentialsSecret: laravel-app-db   # keys: username, password
          databases:
            - laravel-app
      initScriptsDatabase: laravel-app
      initScripts:
        - CREATE EXTENSION IF NOT EXISTS pg_trgm;
        - CREATE EXTENSION IF NOT EXISTS pgcrypto;
```

Each user owns its databases and their `public` schema, which is closed to `PUBLIC`.

### MySQL (Percona XtraDB Cluster)

`everest-secrets-<cluster>` holds the `root` password under the key `root`; the cluster is reached through its
HAProxy (or ProxySQL) service.

```yaml
databases:
  mysql:
    - name: wordpress-db-init
      clusterName: my-mysql
      adminCredentialsSecret: everest-secrets-my-mysql
      host: my-mysql-haproxy
      adminUser: root
      passwordKey: root
      databases:
        - wordpress
      users:
        - credentialsSecret: wordpress-db
          databases:
            - wordpress
          privileges:       # default: ALL PRIVILEGES
            - SELECT
            - INSERT
            - UPDATE
            - DELETE
            - CREATE
            - ALTER
            - INDEX
            - DROP
```

### MongoDB (Percona Server for MongoDB)

The admin user needs `userAdmin` on the target databases to manage `users`, and `readWrite` to create
`collections` and run `initScripts`. With the system users kept in `everest-secrets-<cluster>`, use for example
`MONGODB_USER_ADMIN_USER`/`MONGODB_USER_ADMIN_PASSWORD` for users and `MONGODB_DATABASE_ADMIN_*` for collections and
scripts (two entries), or a dedicated admin user with both.

```yaml
databases:
  mongodb:
    - name: app-mongo-users
      clusterName: my-mongo
      adminCredentialsSecret: everest-secrets-my-mongo
      host: my-mongo-rs0
      uriOptions: replicaSet=rs0
      userKey: MONGODB_USER_ADMIN_USER
      passwordKey: MONGODB_USER_ADMIN_PASSWORD
      users:
        - credentialsSecret: appdb-user
          databases:
            - appdb
          roles:            # default: readWrite
            - readWrite
    - name: app-mongo-schema
      clusterName: my-mongo
      adminCredentialsSecret: everest-secrets-my-mongo
      host: my-mongo-rs0
      uriOptions: replicaSet=rs0
      userKey: MONGODB_DATABASE_ADMIN_USER
      passwordKey: MONGODB_DATABASE_ADMIN_PASSWORD
      databases:
        - appdb
      collections:
        - name: users
          database: appdb
      initScripts:          # `db` is initScriptsDatabase (default: the first database)
        - 'db.users.createIndex({ email: 1 }, { unique: true });'
        - 'db.sessions.createIndex({ createdAt: 1 }, { expireAfterSeconds: 3600 });'
```

MongoDB users are created in each of their databases (connect with `authSource=<database>`). MongoDB creates a
database on its first write, so a database without collection only appears once the application writes to it.

Quote init scripts that contain `: ` (YAML would read them as a mapping).

## Security

- Credentials only reach the containers through `secretKeyRef`. PostgreSQL reads them with `\getenv` and quotes
  them with `%L`/`%I`; MySQL receives them hex-encoded and quotes them with `QUOTE()` in prepared statements;
  mongosh reads `process.env`. The MySQL admin password is written to an option file on a memory-backed volume.
- `CREATE ROLE ... PASSWORD`/`CREATE USER ... IDENTIFIED BY` statements can appear in the server logs if statement
  logging is enabled on the cluster, as with any client.
- The pod does not mount the ServiceAccount token: a projected token is mounted read-only into the two kubectl
  wait containers only. With `rbac.create: false`, give the ServiceAccount `get`, `list` and `watch` on
  `databaseclusters.everest.percona.com`, or set `waitForCluster: false`.
- Init scripts are stored in a ConfigMap, readable by whoever can read ConfigMaps in the namespace: keep secrets
  out of them.
- Every container runs as uid and gid 65532 with a read-only root filesystem, no capability, no privilege escalation
  and the `RuntimeDefault` seccomp profile.
- PostgreSQL connects with `sslMode: require` by default; set `verify-full` with a CA when your cluster certificate
  allows it. MySQL uses `PREFERRED`.

## Testing

On every pull request, the repository CI runs `helm lint --strict` with Helm 3 and Helm 4 on the default values and
on each `ci/*-values.yaml` (`default`, `compat`, `e2e`), validates the rendered manifests with kubeconform, runs
`ct lint` and checks the Artifact Hub metadata and the generated README and schema. chart-testing does not install
this chart: it needs the OpenEverest operator.

The end-to-end test (`.github/workflows/e2e.yaml`) installs it instead, in kind, with the client and kubectl images
built from the same commit, against real PostgreSQL 18 (with TLS), MySQL 8.4 and MongoDB 7.0 (replica set) servers and a stand-in for
the operator (a minimal `DatabaseCluster` CRD whose clusters are reported ready once their server is). The Jobs must
complete, then the test logs in as the application users, never the admin, and checks:

- PostgreSQL: TLS login, owner of its database, the extension and table of the init scripts, can create tables there,
  cannot in another database;
- MySQL: encrypted login, exactly the configured privileges on its database and none global, the table of the init
  script, no access to the system tables;
- MongoDB: login and writes on its database, the unique index of the init script is enforced, no access to another
  database;
- kubectl: the wait containers of every Job ran the kubectl image of the commit and saw their cluster ready.

It then gives the users new passwords, runs the Jobs again and repeats the checks, which covers idempotency and
`updateUserPasswords`. It runs on pull requests that touch the chart or its images, on every push to main and every
Tuesday.

Unit tests (`tests/*_test.yaml`, [helm-unittest](https://github.com/helm-unittest/helm-unittest), run by
`.github/workflows/unit.yaml` on pull requests, every push to main and every Tuesday) render the chart without a
cluster and check the security contexts of the Jobs and of the wait containers, the client images, every validation
message, the SQL and scripts generated for each engine with the examples of this README, credentials through
`secretKeyRef` only, the Argo CD hooks and Job settings, and the read-only RBAC.

## Operations

- **Run the Jobs again**: with Argo CD, sync again. With Helm, a changed entry gets a new Job; to re-run an unchanged
  one, delete it (`kubectl delete job -n everest-databases <name>-<hash>`) and `helm upgrade` the release.
- **Rotate an application password**: update the user's Secret, then run the Job again: the user gets the new
  password (`updateUserPasswords: true`), then restart the application.
- **Add a database or a user**: add it to the entry and upgrade; the Job of that entry gets a new name and runs.

## Upgrading

### To 2026.11.8

- **Removed: `securityContext`** (deprecated since 2026.10.1, removed not before 2026-11-19). Set
  `podSecurityContext` instead, with the same keys:

  ```yaml
  # before
  securityContext:
    runAsUser: 1000
    fsGroup: 1000
  # from 2026.11.8
  podSecurityContext:
    runAsUser: 1000
    fsGroup: 1000
  ```

  The keys you set replace the defaults one by one (the others, such as `runAsNonRoot` and `seccompProfile`, stay),
  as with `securityContext`. The chart no longer reads `securityContext`, and the values schema accepts unknown keys:
  values that still set it install and upgrade without an error or a warning, but the pods then run with
  `podSecurityContext` alone (uid and gid 65532 by default). Move the settings before upgrading if you need them, for
  example a uid range that your cluster enforces.
- The Jobs get new names (the hash covers the chart version) and run again, which is harmless.

### To 2026.11.7

No value to change:

- The wait containers run `ghcr.io/unxwares/kubectl:v1.37.3` instead of `registry.k8s.io/kubectl:v1.37.2`: kubectl of
  the same Kubernetes release line, built by UnxWares with the Go module updates the official image lacks, with the
  same entrypoint. Allow pulls from `ghcr.io` if your nodes go through a mirror. To keep the official image, set
  `image.kubectl.repository: registry.k8s.io/kubectl`. Values that set `image.kubectl.tag` or `image.kubectl.digest`
  without a repository keep the official image, as before.
- The Jobs get new names (the hash covers the chart version and the images) and run again, which is harmless.

### To 2026.11.1

No value to change, unless you pin the client images:

- The default client images are now `ghcr.io/unxwares/postgresql-client`, `ghcr.io/unxwares/mysql-client` and
  `ghcr.io/unxwares/mongosh`: the clients alone instead of whole database server images (297 known vulnerabilities
  down to 47). The official `postgres`, `mysql` and `mongo` images still work through `image.*`; allow pulls from
  `ghcr.io` if your nodes go through a mirror.
- PostgreSQL: the application user also gets the default privileges on sequences of the `public` schema. Before,
  inserting into a table with a `serial` or identity column created by an init script failed with
  `permission denied for sequence`. Default privileges only apply to objects created afterwards: for such tables
  created by an earlier version, grant the sequences once, as the admin user
  (`GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO "<user>";` in the application database).

### To 2026.10.1

- **Images (BREAKING)**: the Jobs no longer run `apk add` on `alpine:3.19`. `image.postgresql`, `image.mysql` and
  `image.mongodb` are now `{repository, tag, digest}` objects pointing to the official client images, plus
  `image.kubectl`. Remove any `image.*` or per-entry `image:` override that pointed to Alpine: the chart refuses it.
  The MySQL client is now Oracle MySQL 8.4 (TLS `PREFERRED`, see `sslMode`).
- **Job names**: Jobs and their ConfigMaps are named `<name>-<hash>`. Helm deletes the old `<name>` Jobs on upgrade;
  adapt scripts that use `job/<name>` (`kubectl get jobs -l app.kubernetes.io/instance=<release>`). The MySQL
  component label stays `mariadb-init`; the custom `job-name` pod label is gone (Kubernetes still adds `job-name`
  and `batch.kubernetes.io/job-name`).
- **ServiceAccount**: with `rbac.create: true` the Jobs run as a new `<release>-openeverest-database-tools`
  ServiceAccount instead of `default`. The old default value `rbac.serviceAccountName: default` is ignored; any
  other name keeps its previous meaning (an existing account the Role is bound to).
- **Security context**: pods run as uid/gid 65532 with a read-only root filesystem (`HOME` and the writable paths
  live on a `/tmp` emptyDir). `securityContext` is deprecated but still merged into the pod security context (until
  2026.11.8, which removes it); use `podSecurityContext` and `containerSecurityContext`.
- **Passwords**: existing users now get their password reset to the value of their Secret on every run. Set
  `global.updateUserPasswords: false` to keep the previous create-only behaviour.
- **PostgreSQL**: the admin connects to `adminDatabase` (`postgres`) instead of a database named after the admin
  user; init scripts run there unless `initScriptsDatabase` is set.
- **MongoDB**: the Job works now (it always failed before). Init scripts run with `db` set to
  `initScriptsDatabase` (default: first entry of `databases`).

## Deprecations

No value is deprecated at the moment. Deprecated values still work until their removal date; the release notes
(`helm install`/`helm upgrade` output) print a warning while they are set. The list, removed values included, is kept
in [deprecations.yaml](https://github.com/UnxWares/helm/blob/main/charts/openeverest-database-tools/deprecations.yaml).

## Troubleshooting

```bash
kubectl get jobs -n everest-databases -l app.kubernetes.io/instance=<release>
kubectl logs -n everest-databases job/<name>-<hash> -f
kubectl logs -n everest-databases job/<name>-<hash> -c wait-cluster-ready
kubectl describe job -n everest-databases <name>-<hash>
```

- **Waiting forever**: `kubectl get databaseclusters -n everest-databases` must show the cluster `ready`.
  `Forbidden` in the wait logs means the ServiceAccount cannot read DatabaseClusters (see `rbac.*`).
- **Pod stuck in `CreateContainerConfigError`**: a Secret or key referenced by the entry does not exist.
- **Timed out connecting**: check `host`/`hostKey`, `port`, `sslMode` and the NetworkPolicies of the namespace
  (the pods carry `app.kubernetes.io/component: postgresql-init|mariadb-init|mongodb-init`).

## Uninstalling

```bash
helm uninstall db-tools --namespace everest-databases
```

This removes the Jobs, ConfigMaps and RBAC of the release. It never touches the clusters: the databases, users,
grants and collections the Jobs created stay, and so do the credential Secrets (they are yours). Drop them in the
cluster yourself if they are no longer needed.

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| affinity | object | `{}` | Affinity rules. |
| annotations | object | `{}` | Annotations added to every Job. |
| containerSecurityContext | object | `{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"privileged":false,"readOnlyRootFilesystem":true}` | Container security context of every container. |
| databases.mongodb | list | `[]` | MongoDB (Percona Server for MongoDB) Jobs. |
| databases.mysql | list | `[]` | MySQL (Percona XtraDB Cluster) Jobs. |
| databases.postgresql | list | `[]` | PostgreSQL Jobs. |
| extraEnv | list | `[]` | Extra environment variables of the client containers (merged with the per-entry `extraEnv`/`env`). |
| fullnameOverride | string | `""` | Override the full resource names. |
| global.activeDeadlineSeconds | int | `nil` | Maximum duration of a Job in seconds, retries included (`null` for no limit). |
| global.annotations | object | `{}` | Annotations added to every Job. |
| global.argocd.enabled | bool | `true` | Add the Argo CD hook annotations to the Jobs. |
| global.argocd.hook | string | `"Sync"` | Argo CD hook phase (`PreSync`, `Sync`, `PostSync`...). |
| global.argocd.hookDeletePolicy | string | `"HookSucceeded"` | Argo CD hook delete policy. |
| global.argocd.syncOptions | string | `"Replace=true"` | Argo CD sync options of the Jobs. |
| global.backoffLimit | int | `5` | Retries before a Job is marked failed. |
| global.connectTimeoutSeconds | int | `120` | How long the client keeps retrying to connect and authenticate, in seconds. |
| global.namespace | string | `"everest-databases"` | Namespace of the OpenEverest DatabaseClusters and their credential Secrets. Jobs, ConfigMaps and RBAC are created there. Empty uses the release namespace. |
| global.restartPolicy | string | `"OnFailure"` | Pod restart policy. |
| global.ttlSecondsAfterFinished | int | `180` | Seconds before a finished Job is garbage collected (`null` keeps it). |
| global.updateUserPasswords | bool | `true` | Reset the password of users that already exist to the value of their Secret. |
| global.waitForCluster | bool | `true` | Wait for the DatabaseCluster to exist and report `status.status: ready` (kubectl init containers) before connecting. |
| global.waitTimeoutSeconds | int | `300` | Timeout of each wait step (creation, then readiness), in seconds. |
| image.kubectl.digest | string | `""` | kubectl image digest (`sha256:...`). |
| image.kubectl.repository | string | `""` | kubectl image repository (wait init containers). Empty: `ghcr.io/unxwares/kubectl`, kubectl built from the Kubernetes release sources with current Go modules (distroless, non-root, rebuilt twice a week); but when `tag` or `digest` is set, the official `registry.k8s.io/kubectl`, the default of the releases before 2026.11.7, for which such values were written. Set `registry.k8s.io/kubectl` to run the official image. |
| image.kubectl.tag | string | `""` | kubectl image tag. Empty: `v1.37.3`, the Kubernetes release the chart is tested with (both images use the Kubernetes release tags). |
| image.mongodb.digest | string | `""` | MongoDB client image digest (`sha256:...`). |
| image.mongodb.repository | string | `"ghcr.io/unxwares/mongosh"` | MongoDB client image repository (mongosh). `docker.io/library/mongo` also works. |
| image.mongodb.tag | string | `"2.14.3"` | MongoDB client image tag (mongosh version). |
| image.mysql.digest | string | `""` | MySQL client image digest (`sha256:...`). |
| image.mysql.repository | string | `"ghcr.io/unxwares/mysql-client"` | MySQL client image repository (mysql). `docker.io/library/mysql` also works. |
| image.mysql.tag | string | `"8.4"` | MySQL client image tag (MySQL release series, latest client at each weekly rebuild). |
| image.postgresql.digest | string | `""` | PostgreSQL client image digest (`sha256:...`). |
| image.postgresql.repository | string | `"ghcr.io/unxwares/postgresql-client"` | PostgreSQL client image repository (psql). `docker.io/library/postgres` with an `-alpine` tag also works. |
| image.postgresql.tag | string | `"18"` | PostgreSQL client image tag (PostgreSQL major version, latest minor release at each weekly rebuild). |
| image.pullPolicy | string | `"IfNotPresent"` | Image pull policy of every container. |
| imagePullSecrets | list | `[]` | Secrets for pulling images from a private registry. |
| labels | object | `{}` | Labels added to every Job and its pods. |
| nameOverride | string | `""` | Override the chart name. |
| nodeSelector | object | `{}` | Node selector. |
| podAnnotations | object | `{}` | Annotations added to every Job pod. |
| podSecurityContext | object | `{"fsGroup":65532,"fsGroupChangePolicy":"OnRootMismatch","runAsGroup":65532,"runAsNonRoot":true,"runAsUser":65532,"seccompProfile":{"type":"RuntimeDefault"}}` | Pod security context. The client images run fine as any uid: HOME points to the /tmp emptyDir. |
| priorityClassName | string | `""` | Priority class of the Job pods. |
| rbac.create | bool | `true` | Create a ServiceAccount (unless `rbac.serviceAccountName` names an existing one) and a Role/RoleBinding allowing it to read DatabaseClusters. |
| rbac.serviceAccountName | string | `""` | Existing ServiceAccount to run the Jobs as. Empty: a dedicated `<release>-openeverest-database-tools` account is created when `rbac.create` is true, `default` otherwise. The former default value `default` is ignored when `rbac.create` is true. |
| resources | object | `{"limits":{"memory":"512Mi"},"requests":{"cpu":"10m","memory":"64Mi"}}` | Resources of every container (overridable per entry with `resources`). |
| tolerations | list | `[]` | Tolerations. |

## License

The chart is released under the MIT license. OpenEverest is licensed under the Apache-2.0 license.
Report security issues privately as described in [SECURITY.md](https://github.com/UnxWares/helm/blob/main/SECURITY.md).
