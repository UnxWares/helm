# Bind9 Helm Chart

![Version: 2026.11.8](https://img.shields.io/badge/Version-2026.11.8-informational?style=flat-square) ![Type: application](https://img.shields.io/badge/Type-application-informational?style=flat-square) ![AppVersion: 9.20.31](https://img.shields.io/badge/AppVersion-9.20.31-informational?style=flat-square)
[![UWOSC: maintained](https://helm.unxwares.studio/assets/uwosc/mini-maintained.svg)](https://helm.unxwares.studio/#open-source)

[ISC BIND 9](https://www.isc.org/bind/) is the reference implementation of the DNS protocol: it serves as an
authoritative server, a recursive resolver or both. This chart runs `named` as a Deployment, configured with your own
`named.conf` and zone files, from a BIND image built by UnxWares from the signed ISC release (`ghcr.io/unxwares/bind9`)
or from the official `internetsystemsconsortium/bind9` image, with an optional Prometheus exporter (`bind_exporter`,
built by UnxWares by default). The chart is maintained by UnxWares.

## Features

- Authoritative or recursive DNS, configured with your own `named.conf` (`bind.namedConf`) and zone files
  (`bind.zones`). The default configuration is authoritative only: no recursion, no zone transfers, version hidden.
- named from `ghcr.io/unxwares/bind9` by default: BIND built from the ISC release tarball (SHA-256 and OpenPGP
  signature checked) with the build options, paths and user of the official image, rebuilt twice a week on current
  Alpine packages, for amd64 and arm64. The official ISC image stays available (`imageProvider: upstream`).
- Hardened: named runs as the `bind` user (uid 53) from the start, without any capability; the pods meet the
  `restricted` Pod Security Standard. Read-only root filesystem, seccomp `RuntimeDefault`, no service account token.
- Pods restart on their own when `named.conf` or a zone file changes (checksum annotation), and not on a chart
  upgrade that changes neither.
- Optional persistence for `/var/lib/bind` (dynamic zones, journals, secondary zones, DNSSEC keys).
- Prometheus metrics through a `bind_exporter` sidecar and an optional ServiceMonitor.
- ClusterIP, NodePort or LoadBalancer DNS Service; the metrics and rndc ports are on a separate admin Service, so
  publishing DNS never publishes them.
- PodDisruptionBudget, NetworkPolicy, topology spread constraints and HorizontalPodAutoscaler.
- `helm test` checks that the server answers over UDP and TCP; an end-to-end test in CI checks the answers of the
  zones, the metrics and the NetworkPolicy (see [Testing](#testing)).

## Architecture

With a release named `my-dns`, the resources are called `my-dns-bind9` (or just the release name when it already
contains `bind9`). This is `<fullname>` below.

| Resource | Name | Created when | Content |
|----------|------|--------------|---------|
| Deployment | `<fullname>` | always | container `bind9` (named), plus container `bind9-exporter` with `metrics.enabled`; no init container |
| ConfigMap | `<fullname>-config` | always | `named.conf` (`bind.namedConf`, preceded by a `statistics-channels` block with `metrics.enabled`) and one `<key>.zone` per entry of `bind.zones` |
| Service | `<fullname>` | `service.enabled` (default) | `dns-tcp` and `dns-udp` on 53, nothing else |
| Service | `<fullname>-admin` | `metrics.enabled` or `service.exposeRndc` | `metrics` on 9119 with `metrics.enabled`, `rndc` on 953 with `service.exposeRndc`; type `adminService.type` (ClusterIP) |
| PersistentVolumeClaim | `<fullname>-pvc` | `persistence.enabled` without `persistence.existingClaim` | `/var/lib/bind`, annotated `helm.sh/resource-policy: keep` |
| ServiceAccount | `<fullname>` | `serviceAccount.create` (default) | token not mounted |
| HorizontalPodAutoscaler | `<fullname>` | `autoscaling.enabled` | CPU target `autoscaling.targetCPUUtilizationPercentage`, memory target `autoscaling.targetMemoryUtilizationPercentage` when set |
| PodDisruptionBudget | `<fullname>` | `podDisruptionBudget.enabled` | `minAvailable`, or `maxUnavailable` when set |
| NetworkPolicy | `<fullname>` | `networkPolicy.enabled` | ingress: DNS open, rndc and metrics from `networkPolicy.adminAllowedFrom` only |
| ServiceMonitor | `<fullname>` | `metrics.enabled`, `metrics.serviceMonitor.enabled` and the `monitoring.coreos.com/v1` CRD | scrapes the `metrics` port of the admin Service |
| Pod (`helm test`) | `<fullname>-test-dns` | `service.enabled` | see [Testing](#testing) |

The chart creates no Secret. Volumes of the `bind9` container:

| Mount | Volume | Purpose |
|-------|--------|---------|
| `/etc/bind/named.conf`, `/etc/bind/<key>.zone` | the ConfigMap (read-only) | configuration and static zones |
| `/var/lib/bind` | the PVC with `persistence.enabled`, otherwise an emptyDir (`persistence.emptyDirSizeLimit`) | files named writes: dynamic zones, journals, secondary zones, keys |
| `/var/cache/bind` | emptyDir, 64Mi | named's working directory (`directory` option): managed keys, dumps |
| `/run/named` | emptyDir, 1Mi | pid file |
| `/tmp` | emptyDir, 16Mi | temporary files |

The exporter reads named's statistics channel on `127.0.0.1:8053` inside the pod and serves Prometheus metrics on
`service.ports.metrics` (9119), reached through the admin Service.

## Images

| Container | `imageProvider: unxwares` (default) | `imageProvider: upstream` | Values |
|-----------|-------------------------------------|---------------------------|--------|
| `bind9` (and the `helm test` pod) | `ghcr.io/unxwares/bind9:9.20.31` | `docker.io/internetsystemsconsortium/bind9:9.20` | `image.repository`, `image.tag`, `image.digest` |
| `bind9-exporter` (`metrics.enabled`) | `ghcr.io/unxwares/bind-exporter:0.8.0-67-g2a8cb35` | `docker.io/prometheuscommunity/bind-exporter:master@sha256:a1f46e6abf8d284a158a1ba0e3275bc2e17f9119ec227f18bdb20019d24b3bcf` | `metrics.image.repository`, `metrics.image.tag`, `metrics.image.digest` |

`imageProvider` selects both images; `image.repository` or `metrics.image.repository` replaces one of them (a mirror,
your own build). An empty `image.tag` follows the image: the chart `appVersion` (`9.20.31`, the BIND release) for
the UnxWares image, its branch (`9.20`) for the ISC image (any repository ending in
`internetsystemsconsortium/bind9`).

**Set the repository with every tag or digest you pin.** A tag or digest set without its repository follows
`imageProvider` in this release, so it selects the UnxWares image by default. This is deprecated: chart releases
published from 2026-12-30 on select the official image for it (see [Deprecations](#deprecations)).

- `imageProvider: unxwares` (default):
  - named: BIND built by UnxWares from the ISC release tarball, checked against its SHA-256 and the OpenPGP signature
    of an ISC code-signing key. It has the base (Alpine 3.24), the build options (DNS over TLS and HTTPS, GeoIP2,
    LMDB, GSS-TSIG, dnstap, JSON and XML statistics), the paths (`/etc/bind`, `/var/cache/bind`, `/var/lib/bind`,
    `/run/named`), the ports and the user (`bind`, uid 53) of the official image, so the same `named.conf` and
    volumes work with both. ISC rebuilds its image at each BIND release; this one is rebuilt twice a week on the
    current Alpine packages, and sooner when the CVE watch finds a critical or high vulnerability that a rebuild
    fixes. It is published for `linux/amd64` and `linux/arm64`, scanned and signed; see
    [images/](https://github.com/UnxWares/helm/tree/main/images).
  - exporter: bind_exporter built by UnxWares from its sources, the `master` branch at commit `2a8cb35` (67 commits
    after `v0.8.0`), with Go 1.27 and current `golang.org/x` modules (proposed upstream in
    [prometheus-community/bind_exporter#301](https://github.com/prometheus-community/bind_exporter/pull/301)), as a
    static binary on a distroless base, running as `nobody`. It is rebuilt twice a week, scanned and signed.
- `imageProvider: upstream`:
  - named: the official ISC image. ISC publishes one tag per maintained branch (`9.18`, `9.20`, `9.21`) and moves it
    to each new patch release: `9.20` is the current stable branch, `9.21` the development branch. It is published
    for `linux/amd64` only: the chart then keeps the pods on amd64 nodes (see [Scheduling](#scheduling)).
  - exporter: the Prometheus community image, its `master` build of 2026-10-14 pinned by digest. `v0.8.0`, its latest
    release (November 2024), was built with an old Go toolchain: set `metrics.image.tag: v0.8.0` to use it.

To keep the ISC image for named only, set `image.repository: docker.io/internetsystemsconsortium/bind9`: the tag
and the node selector follow.

To pin an image, set its `digest`: it takes precedence over the tag. Read the current digest of a tag with:

```bash
docker buildx imagetools inspect ghcr.io/unxwares/bind9:9.20.31   # prints "Digest: sha256:..."
```

```yaml
image:
  repository: docker.io/internetsystemsconsortium/bind9
  digest: sha256:978201d91548ec63c3b1c1befd5e6a3c9fa127f79f9058fd82d8e3493fe90ce1   # ISC 9.20 on 2026-11-18 (9.20.31)
```

The UnxWares tags also exist per build (`9.20.31-<YYYYMMDD>`): set one of them with the UnxWares repository to pin
that build.

```yaml
image:
  repository: ghcr.io/unxwares/bind9
  tag: 9.20.31-20261201
```

Known vulnerabilities of the images the charts of this repository can deploy are tracked in the
[CVE watch issue](https://github.com/UnxWares/helm/issues?q=is%3Aissue+is%3Aopen+label%3Acve-watch).

## Requirements

Kubernetes: `>=1.27.0-0`

- **Kubernetes 1.27 to 1.29**: supported; the preStop hook (see
  [Shutdown and rolling updates](#shutdown-and-rolling-updates)) runs `sleep` from the image there, and uses the
  `sleep` lifecycle action from 1.30, where that action is enabled by default.
- **Node architecture**: `linux/amd64` or `linux/arm64` with the UnxWares image. The ISC image
  (`imageProvider: upstream`) has no arm64 build: the chart then keeps the pods on amd64 nodes, so the cluster needs
  at least one (see [Scheduling](#scheduling)).
- **Pod sysctl**: the pods set `net.ipv4.ip_unprivileged_port_start=53`, one of the sysctls Kubernetes considers safe
  (allowed by default, and by the `restricted` Pod Security Standard). A policy engine that forbids every sysctl
  rejects the pods: see [Security](#security) for the alternatives.
- **Storage**: only with `persistence.enabled`: a default StorageClass, `persistence.storageClass`, or an existing
  PVC (`persistence.existingClaim`). `ReadWriteOnce` is enough for a single replica.
- **Exposure outside the cluster**: DNS is UDP and TCP, not HTTP, so there is no Ingress or Gateway API route. Use a
  `LoadBalancer` Service (MetalLB, cloud load balancer) that supports UDP and a Service mixing UDP and TCP on the same
  port, or a `NodePort` Service.
- **Optional**: the Prometheus Operator CRDs for the ServiceMonitor, metrics-server for the HorizontalPodAutoscaler,
  and a CNI that enforces NetworkPolicies for `networkPolicy.enabled`.

## Installation

```bash
helm repo add unxwares https://helm.unxwares.studio
helm repo update
helm install my-dns unxwares/bind9 --namespace dns-system --create-namespace -f my-values.yaml
```

Charts are signed with the UnxWares Helm Charts OpenPGP key (fingerprint
`7902 E52E A435 EF27 C643  2E53 78D6 B532 C599 DA9B`, public key https://helm.unxwares.studio/pgp-public-key.asc).
To verify the package before installing it:

```bash
curl -fsSL https://helm.unxwares.studio/pgp-public-key.asc | gpg --import
gpg --export 7902E52EA435EF27C6432E5378D6B532C599DA9B > ~/.gnupg/unxwares-helm.gpg
helm install my-dns unxwares/bind9 --namespace dns-system --create-namespace -f my-values.yaml \
  --verify --keyring ~/.gnupg/unxwares-helm.gpg
```

See also [verifying signatures](https://github.com/UnxWares/helm/blob/main/SECURITY.md#verifying-chart-signatures).

Without values, named starts with no zone and answers REFUSED to every query. A real install needs at least your
zones in `bind.namedConf` and `bind.zones` (see the
[authoritative server example](#authoritative-dns-server-with-zones)) and, to serve clients outside the cluster, a
`NodePort` or `LoadBalancer` Service (see [Exposure](#exposure)).

After the install, query the server from inside the pod, or through a port-forward (TCP only, hence `dig +tcp`):

```bash
kubectl exec -n dns-system deploy/my-dns-bind9 -c bind9 -- dig @127.0.0.1 www.example.com

kubectl port-forward -n dns-system svc/my-dns-bind9 5353:53
dig +tcp -p 5353 @127.0.0.1 www.example.com
```

Pods of the cluster reach it at `my-dns-bind9.dns-system.svc` on port 53.

## Configuration

### named.conf and zone files

`bind.namedConf` is the whole `named.conf`. Each entry of `bind.zones` becomes the file `/etc/bind/<key>.zone` (the
key must be a valid ConfigMap key: letters, digits, `-`, `_` and `.`). Reference it from a `zone` statement:

```yaml
bind:
  namedConf: |
    options {
      directory "/var/cache/bind";
      listen-on { any; };
      listen-on-v6 { any; };
      recursion no;
      allow-transfer { none; };
      version none;
    };
    zone "example.org" {
      type primary;
      file "/etc/bind/example-org.zone";
    };
  zones:
    example-org: |
      $TTL 3600
      @   IN SOA ns1.example.org. hostmaster.example.org. ( 2026110201 3H 15M 1W 1H )
      @   IN NS  ns1.example.org.
      ns1 IN A   192.0.2.1
      www IN A   192.0.2.10
```

- Keep `directory "/var/cache/bind";`: it is the only writable working directory (the root filesystem is read-only).
- Keep `127.0.0.1` in `listen-on` (`any` includes it): the liveness and readiness probes run `dig @127.0.0.1`.
- Files under `/etc/bind` are read-only. Use `bind.zones` for static zones. Zones that named writes (dynamic updates,
  secondary zones, inline signing) need their `file`, journal and keys under `/var/lib/bind`, with persistence
  enabled to keep them across restarts.
- Any change to `named.conf` or a zone restarts the pods (rolling update, or `Recreate` with a `ReadWriteOnce`
  volume). Increase the SOA serial when you change a zone that has secondaries.
- A ConfigMap is limited to 1 MiB: mount large zones from your own ConfigMap or volume
  (see [Extra arguments, volumes and mounts](#extra-arguments-volumes-and-mounts)).
- Logs go to stderr (`named -g`): do not configure `logging` channels that write to files, unless you mount a
  writable volume for them.

### Persistence

Without persistence, `/var/lib/bind` is an emptyDir and its content is lost when the pod is replaced.

```yaml
persistence:
  enabled: true
  size: 5Gi
  storageClass: "standard"   # empty: the cluster default
  # existingClaim: my-bind-data
```

- The chart creates the PVC `<fullname>-pvc`, unless `persistence.existingClaim` is set, and keeps it on uninstall.
- With a `ReadWriteOnce` volume the Deployment uses the `Recreate` strategy: an upgrade stops the old pod before the
  new one starts (a short interruption). Keep `replicaCount: 1`.
- `fsGroup: 53` makes the files of the volume accessible to named.
- Without persistence, `persistence.emptyDirSizeLimit` caps the emptyDir (e.g. `256Mi`).

### Exposure

The Service is `ClusterIP` by default. To serve clients outside the cluster:

```yaml
service:
  type: LoadBalancer
  externalTrafficPolicy: Local       # keep the client source address
  loadBalancerSourceRanges: []       # restrict who reaches the load balancer, when your provider supports it
  annotations: {}                    # e.g. MetalLB or cloud load balancer settings
```

or with fixed node ports:

```yaml
service:
  type: NodePort
  ports:
    dnsTcpNodePort: 30053
    dnsUdpNodePort: 30053
```

- `service.externalTrafficPolicy` and the node ports only apply to `NodePort` and `LoadBalancer` Services;
  `service.loadBalancerIP` and `service.loadBalancerSourceRanges` only to `LoadBalancer`.
- With the default `Cluster` traffic policy, the source address of external clients is replaced by a node address.
  named ACLs (`allow-query`, `allow-recursion`, `allow-transfer`) then see a cluster address: set
  `externalTrafficPolicy: Local` whenever an ACL depends on the client address.
- `service.ports.dnsTcp` and `service.ports.dnsUdp` change the Service ports only; named always listens on 53 in the
  pod.
- The `metrics` port (with `metrics.enabled`) and the `rndc` port (with `service.exposeRndc`) are not on the DNS
  Service: they are on the admin Service `<fullname>-admin`, a `ClusterIP` Service unless you change
  `adminService.type`. Publishing DNS does not publish them.

### rndc and keys from Secrets

The chart does not configure rndc. To use it, add a key and a `controls` statement to `named.conf`. Keep keys (rndc,
TSIG) out of `bind.namedConf`, which is stored in a ConfigMap: put them in a Secret and include the file.

```bash
kubectl exec -n dns-system deploy/my-dns-bind9 -c bind9 -- tsig-keygen -a hmac-sha256 rndc-key > rndc.key
kubectl exec -n dns-system deploy/my-dns-bind9 -c bind9 -- tsig-keygen -a hmac-sha256 transfer-key > transfer.key
kubectl create secret generic bind9-keys -n dns-system --from-file=rndc.key --from-file=transfer.key
```

```yaml
volumes:
  - name: bind-keys
    secret:
      secretName: bind9-keys
      defaultMode: 0440
volumeMounts:
  - name: bind-keys
    mountPath: /etc/bind/keys
    readOnly: true
bind:
  namedConf: |
    include "/etc/bind/keys/rndc.key";
    include "/etc/bind/keys/transfer.key";
    controls {
      inet 127.0.0.1 port 953 allow { 127.0.0.1; } keys { "rndc-key"; };
    };
    options {
      directory "/var/cache/bind";
      listen-on { any; };
      listen-on-v6 { any; };
      recursion no;
      allow-transfer { none; };
      version none;
    };
    zone "example.com" {
      type primary;
      file "/etc/bind/example-com.zone";
      allow-transfer { key "transfer-key"; };
    };
```

With this `controls` statement rndc only works from inside the pod:
`kubectl exec -n dns-system deploy/my-dns-bind9 -c bind9 -- rndc -k /etc/bind/keys/rndc.key status`. To reach it
from elsewhere, listen on `inet *` with an `allow` list, set `service.exposeRndc: true` (the port is added to the
admin Service `<fullname>-admin`) and restrict it with `networkPolicy.adminAllowedFrom`. To reach it from outside the
cluster, set `adminService.type` (and `service.ports.rndcNodePort`); the admin Service then also publishes the metrics
port when `metrics.enabled` is set.

### Replicas, autoscaling and disruption budget

```yaml
replicaCount: 2
podDisruptionBudget:
  enabled: true
  minAvailable: 1        # or maxUnavailable: 1
```

- Several replicas are fine for static zones (from `bind.zones`): each pod loads the same files.
- Zones that named writes (dynamic updates, inline signing) need a single writer: keep one replica with persistence,
  and run secondaries in other releases if you need more servers.
- `autoscaling.enabled` creates a HorizontalPodAutoscaler between `autoscaling.minReplicas` and
  `autoscaling.maxReplicas` on `autoscaling.targetCPUUtilizationPercentage` (and
  `autoscaling.targetMemoryUtilizationPercentage` when set); `replicaCount` is then ignored. Use it with static zones
  only, and with metrics-server.
- A PodDisruptionBudget with `minAvailable: 1` and a single replica blocks node drains: enable it with 2 replicas or
  more.

### Scheduling

```yaml
nodeSelector: {}
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: kubernetes.io/hostname
    whenUnsatisfiable: ScheduleAnyway
    labelSelector:
      matchLabels:
        app.kubernetes.io/name: bind9
        app.kubernetes.io/instance: my-dns
priorityClassName: ""
tolerations: []
affinity: {}
```

`nodeSelector` is empty by default and also applies to the `helm test` pod. The UnxWares image runs on amd64 and
arm64 nodes. When named runs the ISC image (`imageProvider: upstream`, or an `image.repository` ending in
`internetsystemsconsortium/bind9`), which is published for amd64 only, the chart adds `kubernetes.io/arch: amd64`
to your node selector; setting `kubernetes.io/arch` yourself replaces it (`null` removes it).

The chart sets no topology spread constraint by default.

### Resources and probes

Defaults: `bind9` requests 50m CPU and 64Mi memory, limited to 512Mi; the exporter requests 10m and 32Mi, limited to
128Mi. A recursive resolver with a large cache needs more memory: raise `resources.limits.memory` and set
`max-cache-size` in `options`.

The liveness and readiness probes run `dig @127.0.0.1 version.bind txt chaos`, which succeeds as soon as named
answers, whatever the answer. Override `livenessProbe` and `readinessProbe` (or `metrics.livenessProbe` and
`metrics.readinessProbe`) to change them.

### Shutdown and rolling updates

```yaml
preStopSleepSeconds: 5             # 0 removes the preStop hook
terminationGracePeriodSeconds: 30  # must be greater than preStopSleepSeconds
```

When a pod is deleted (rolling update, drain, scale down), Kubernetes removes it from the Service endpoints and stops
its containers at the same time. Nodes and load balancers take a moment to stop sending it traffic: without a delay,
named would already be gone and the queries sent to it meanwhile would be refused. A `preStop` hook keeps named
answering for `preStopSleepSeconds` (5 s) before it gets SIGTERM; the exporter stops at once.

- On Kubernetes 1.30 and later the hook is the `sleep` lifecycle action. On older clusters, where that action is off
  by default, the chart renders an `exec` hook that runs `sleep` from the image instead (both images have it; check
  that a custom `image.repository` does too). The chart picks the form from the Kubernetes version Helm reports: with
  `helm template`, pass `--kube-version`.
- `terminationGracePeriodSeconds` covers the sleep and the stop of named after SIGTERM: the chart refuses a value
  that is not greater than `preStopSleepSeconds`.
- With a single replica on a `ReadWriteOnce` volume (`Recreate` strategy), there is no other pod to take over: the
  delay keeps the old pod answering a little longer, but the restart still interrupts DNS.

### NetworkPolicy

```yaml
networkPolicy:
  enabled: true
  adminAllowedFrom:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: monitoring
```

The policy only covers ingress. DNS (53 UDP and TCP) stays open to everyone: access control is done by named
(`allow-query`, `allow-recursion`, `allow-transfer`). The rndc and metrics ports only accept the peers of
`networkPolicy.adminAllowedFrom`; with an empty list nobody reaches them, Prometheus included. Egress is not
restricted (recursion, forwarding, zone transfers and NOTIFY need it).

### Metrics

```yaml
metrics:
  enabled: true
  statsGroups: [server, view]
  serviceMonitor:
    enabled: true
    labels:
      release: kube-prometheus-stack
    endpoints:
      - port: metrics
        scheme: http
        interval: 30s
```

- `metrics.enabled` adds the `statistics-channels` block (`127.0.0.1` port 8053, local access only) at the top of
  `named.conf`, the `bind9-exporter` sidecar and the admin Service `<fullname>-admin` with its `metrics` port. Do not
  declare another statistics channel on the same address and port in `bind.namedConf`.
- `metrics.statsGroups` selects the statistics groups the exporter collects (`server`, `view`; `tasks` is
  deprecated).
- The ServiceMonitor selects the admin Service. It is only rendered when `metrics.enabled` is true and the
  `monitoring.coreos.com/v1` CRD exists. `metrics.serviceMonitor.endpoints` is used as is (add `interval`,
  `scrapeTimeout`, relabelings...).
- With `networkPolicy.enabled`, allow your Prometheus in `networkPolicy.adminAllowedFrom`.

### Extra arguments, volumes and mounts

```yaml
bind:
  args:
    - "-4"               # IPv4 only, e.g. when pods have no IPv6
volumes:
  - name: custom-config
    configMap:
      name: custom-config
volumeMounts:
  - name: custom-config
    mountPath: /etc/bind/custom.conf
    subPath: custom.conf
    readOnly: true
```

`bind.args` are appended to `named -g`. `volumes` are added to the pod and `volumeMounts` to the `bind9`
container: include the mounted files from `bind.namedConf`. The ConfigMap or Secret must exist before the pod starts.

## Examples

### Authoritative DNS server with zones

```yaml
bind:
  namedConf: |
    options {
      directory "/var/cache/bind";
      listen-on { any; };
      listen-on-v6 { any; };
      recursion no;
      allow-transfer { none; };
      version none;
    };

    zone "example.com" {
      type primary;
      file "/etc/bind/example-com.zone";
    };

  zones:
    example-com: |
      $TTL 3600
      @       IN      SOA     ns1.example.com. admin.example.com. (
                              2026102001 ; Serial
                              3600       ; Refresh
                              900        ; Retry
                              604800     ; Expire
                              86400 )    ; Minimum TTL

      @       IN      NS      ns1.example.com.
      @       IN      A       192.0.2.1
      ns1     IN      A       192.0.2.1
      www     IN      A       192.0.2.10
      mail    IN      A       192.0.2.20
      @       IN      MX  10  mail.example.com.
```

### Forwarding resolver for internal clients

```yaml
bind:
  namedConf: |
    options {
      directory "/var/cache/bind";
      listen-on { any; };
      recursion yes;
      allow-recursion { 10.0.0.0/8; 172.16.0.0/12; 192.168.0.0/16; };
      forwarders {
        9.9.9.9;
        149.112.112.112;
      };
      version none;
    };
```

Never open recursion to the Internet. If this resolver is exposed through a `LoadBalancer`, set
`service.externalTrafficPolicy: Local`: otherwise every client appears with a node address, which `allow-recursion`
accepts.

### Public authoritative server behind a load balancer

```yaml
replicaCount: 3
service:
  type: LoadBalancer
  externalTrafficPolicy: Local
podDisruptionBudget:
  enabled: true
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: kubernetes.io/hostname
    whenUnsatisfiable: DoNotSchedule
    labelSelector:
      matchLabels:
        app.kubernetes.io/name: bind9
```

Combine it with the zones of the first example. `metrics.enabled` is safe here: the metrics port is on the admin
Service, which stays `ClusterIP`.

### Secondary server with persistence

```yaml
persistence:
  enabled: true
  size: 1Gi
bind:
  namedConf: |
    options {
      directory "/var/cache/bind";
      listen-on { any; };
      listen-on-v6 { any; };
      recursion no;
      allow-transfer { none; };
      version none;
    };
    zone "example.com" {
      type secondary;
      primaries { 192.0.2.53; };
      file "/var/lib/bind/example.com.db";
    };
```

The zone transferred from the primary is stored in `/var/lib/bind` and survives restarts. The primary must allow
transfers to this server's source address (usually a node address, since traffic leaving the cluster is
masqueraded) or, better, to a TSIG key (see [rndc and keys from Secrets](#rndc-and-keys-from-secrets)).

## Security

What the chart does by default:

- **Users**: named runs as `bind` (uid 53, `runAsNonRoot`) from the start; it never runs as root. The exporter runs as
  `nobody` (uid 65534). The `helm test` pod runs as uid 53.
- **Capabilities**: none. Every capability is dropped on every container, `allowPrivilegeEscalation: false`, read-only
  root filesystem, seccomp `RuntimeDefault`. named binds port 53 thanks to the pod sysctl
  `net.ipv4.ip_unprivileged_port_start=53`, which only applies to the pod's network namespace. The pods meet the
  `restricted` Pod Security Standard (the end-to-end test installs the chart in a namespace that enforces it).
- **Service account**: a dedicated one, with `automountServiceAccountToken: false` (named never calls the Kubernetes
  API).
- **named defaults**: no recursion, no zone transfers, `version none`. The statistics channel listens on `127.0.0.1`
  and only accepts `127.0.0.1`.
- **Secrets**: the chart creates none. `bind.namedConf` and `bind.zones` are stored in a ConfigMap, readable by
  anyone who can read ConfigMaps in the namespace: mount keys from a Secret instead
  (see [rndc and keys from Secrets](#rndc-and-keys-from-secrets)).
- **NetworkPolicy** (`networkPolicy.enabled`, off by default): DNS open, rndc and metrics restricted to
  `networkPolicy.adminAllowedFrom`.

What is exposed: DNS on 53 (UDP and TCP) to anyone who reaches the DNS Service; the exporter on 9119 with
`metrics.enabled` and rndc on 953 with `service.exposeRndc`, on the admin Service, which is `ClusterIP` by default. A
`NodePort` or `LoadBalancer` DNS Service publishes DNS only.

Caveats:

- Adding `NET_BIND_SERVICE` to a non-root container does not let it bind port 53 on Kubernetes: the capability is
  not given to processes of a non-root user (no ambient capabilities), hence the sysctl. Container runtimes that
  already make every port unprivileged (containerd 2 by default) do not need it, but setting it does no harm.
- If a policy engine forbids the sysctl and your runtime keeps ports below 1024 privileged, the previous mode still
  works: named starts as root and switches to `bind` itself. It does not meet the `restricted` Pod Security Standard:

  ```yaml
  podSecurityContext:
    runAsNonRoot: false
    runAsUser: 0
    runAsGroup: 0
    fsGroup: 53
    seccompProfile:
      type: RuntimeDefault
    sysctls: null        # Helm merges maps: null removes the default sysctl
  securityContext:
    allowPrivilegeEscalation: false
    readOnlyRootFilesystem: true
    capabilities:
      drop: [ALL]
      add: [NET_BIND_SERVICE, SETUID, SETGID]
  bind:
    args: ["-u", "bind"]
  ```
- With a `LoadBalancer` or `NodePort` Service and the default `Cluster` traffic policy, named sees node addresses
  instead of client addresses, so address-based ACLs no longer protect anything. Set `externalTrafficPolicy: Local`,
  and never open recursion to the Internet.
- `adminService.type: LoadBalancer` or `NodePort` publishes the metrics and rndc ports: restrict them with the
  NetworkPolicy and named's `controls` statement.
- The default tags move: the UnxWares tag (`9.20.31`) to each rebuild on current Alpine packages, the ISC tag
  (`9.20`) to each patch release. Pin `image.digest`, or the tag of one UnxWares build, with `image.repository`, if
  you need reproducible deployments.

## Testing

On every pull request, the repository CI checks this chart with:

- `helm lint --strict` with Helm 3 and Helm 4, on the default values and on `ci/default-values.yaml`;
- kubeconform (strict) on the manifests rendered from the default values and from `ci/default-values.yaml`, for
  Kubernetes 1.31 and 1.34;
- the generated `README.md` and `values.schema.json`, which must match `README.md.gotmpl` and `values.yaml`;
- `ah lint` (Artifact Hub metadata).

When the pull request changes the chart, `ct lint` (chart-testing, including the version bump check) and `ct install`
also run: the chart is installed on a kind cluster with `ci/default-values.yaml` (the UnxWares images, two zones, the
metrics sidecar and the NetworkPolicy enabled) and with `ci/upstream-values.yaml` (the ISC image and the Prometheus
community exporter), its pods must become ready, then `helm test` runs. When the pull request also changes
`images/bind9` or `images/bind-exporter`, that image is built and loaded into kind under its published name first.

The test pod `<fullname>-test-dns` (bind9 image, uid 53, read-only root filesystem) queries the Service for
`version.bind TXT CH`, once over UDP and once over TCP. It passes when named answers both, whatever the response
code; it does not check the content of your zones.

The end-to-end test (`.github/workflows/e2e.yaml`, script `.github/scripts/bind9-e2e.sh`) runs on pull requests that
touch the chart, the BIND image or the exporter image, on every push to main and every week. It builds the BIND and
exporter images of the commit, installs the chart on them with `ci/default-values.yaml` in a namespace that enforces
the `restricted` Pod Security Standard, runs `helm test`, then checks from other pods (running the same BIND image,
for `dig`):

- the A and AAAA records over UDP and TCP, the MX, TXT, CNAME and SOA records, the PTR record of the second zone,
  with the authoritative flag, and NXDOMAIN for an unknown name;
- REFUSED for a zone the server does not serve (no recursion), a refused zone transfer, and no version in
  `version.bind`;
- named runs as uid 53 with no capability (from `/proc/1/status` in the container), and is the BIND release of the
  chart `appVersion` (`named -v`);
- the DNS Service only carries the DNS ports, the admin Service the metrics;
- the exporter reports `bind_up 1`, counts the queries made by the test and reports the version its image was built
  from (`bind_exporter_build_info`), for a pod allowed by `networkPolicy.adminAllowedFrom`; a pod that is not allowed
  cannot reach the metrics but still gets DNS answers.

It does not test secondary zones, dynamic updates, DNSSEC or persistence, and it does not run the ISC image (only
`ct install` and `helm test` do).

Run the test after an install:

```bash
helm test my-dns -n dns-system --logs
```

Unit tests (`tests/*_test.yaml`, [helm-unittest](https://github.com/helm-unittest/helm-unittest), run by
`.github/workflows/unit.yaml` on pull requests, every push to main and every Tuesday) render the chart without a
cluster and check the security contexts of named, the exporter and the test pod (uid 53, the port sysctl, no
capability, with both exporter images), the image selection (UnxWares and ISC images and their tags, repository,
digest, exporter provider, repository, tag and digest), the node selector of each image, `named.conf` and the zone
files, the checksum of the configuration and the pod labels (the same with another chart or application version),
persistence and the `Recreate` strategy, the DNS and admin Services and their ports, the ServiceMonitor, the
NetworkPolicy, the HPA and PDB, the preStop hook on both sides of Kubernetes 1.30 and its grace period check, the
release notes, and the examples of this README.

## Operations

- **Backup**: zones from `bind.zones` live in your values: keep them in version control. With persistence, the PVC
  holds what named wrote (dynamic zones, journals, keys, secondary copies): back it up with your volume backup tool
  (CSI VolumeSnapshot, Velero...). `kubectl exec` runs as uid 53, like named, so it can read and copy these files
  (`kubectl exec ... -- tar -cf - -C /var/lib/bind . > bind-data.tar`). Secondary zones need no backup: they are
  transferred again.
- **Restore**: restore the volume, point `persistence.existingClaim` to it, and install or upgrade the release.
- **Scaling**: static zones scale with `replicaCount` or the HorizontalPodAutoscaler. Zones written by named need a
  single replica (see [Replicas](#replicas-autoscaling-and-disruption-budget)).
- **Logs**: named logs to stderr. Add `querylog yes;` to `options` to log every query (verbose).

```bash
kubectl logs -n dns-system deploy/my-dns-bind9 -c bind9
kubectl logs -n dns-system deploy/my-dns-bind9 -c bind9-exporter
kubectl get pods,svc,endpointslices -n dns-system -l app.kubernetes.io/instance=my-dns
kubectl exec -n dns-system deploy/my-dns-bind9 -c bind9 -- cat /etc/bind/named.conf
```

## Deprecations

These still work, but are deprecated. A deprecated item is removed or changed at the earliest 30 days after the
release that deprecated it, in a release that says so in its changes and in [Upgrading](#upgrading); the list is
also in `deprecations.yaml`.

| Deprecated | Replacement | Deprecated since | Changed not before |
|------------|-------------|------------------|--------------------|
| A tag or digest set without a repository selects the image of `imageProvider` (the UnxWares image by default): `image.tag` or `image.digest` without `image.repository`, `metrics.image.tag` or `metrics.image.digest` without `metrics.image.repository` (with `metrics.enabled`) | Set the repository with the tag or digest | 2026.11.7 (2026-11-30) | 2026-12-30 |

Chart releases published from 2026-12-30 on make a tag or digest without a repository select the official image:
`docker.io/internetsystemsconsortium/bind9` for named, `docker.io/prometheuscommunity/bind-exporter` for the exporter.
These were the default repositories up to 2026.11.4 (named) and 2026.11.1 (exporter), and the values that pin a tag
or digest alone were written for them. With `imageProvider: upstream`, nothing changes. Until then, the release notes
print a `WARNING` for each such pin; set the repository now (see [To 2026.11.7](#to-2026117)).

## Upgrading

### To 2026.11.8

- **Pods restart only when what they run changes.** Up to 2026.11.7, every chart upgrade restarted the named pods:
  the `checksum/config` annotation hashed the whole rendered ConfigMap, whose labels carry the chart version, and the
  pod template carried the `helm.sh/chart` and `app.kubernetes.io/version` labels. The annotation now hashes the data
  of the ConfigMap only (`named.conf` and the zones), and the pod template carries the selector labels and
  `app.kubernetes.io/managed-by`; the Deployment and the other objects keep all their labels. A selector or a
  dashboard that reads `helm.sh/chart` or `app.kubernetes.io/version` on the pods should read them on the Deployment,
  or set them with `podLabels` (each change of such a label then restarts the pods, as before).
- **This upgrade restarts the pods once**, since their annotation and labels change (with a `ReadWriteOnce` volume,
  the `Recreate` strategy interrupts DNS for the restart). After that, a chart upgrade restarts them only when their
  spec, `named.conf` or a zone changes.

Nothing to change in your values.

### To 2026.11.7

Nothing changes in what is deployed. If you pin `image.tag` or `image.digest` without `image.repository` (or
`metrics.image.tag` or `metrics.image.digest` without `metrics.image.repository`) with `imageProvider: unxwares` (the
default), the release notes print a `WARNING`: that meaning is deprecated (see [Deprecations](#deprecations)). Set the
repository of the image you run now, so that the change of 2026-12-30 changes nothing for you:

- a UnxWares build (`9.20.31`, `9.20.31-<YYYYMMDD>`, or a digest of it): `image.repository: ghcr.io/unxwares/bind9`;
  for the exporter (`0.8.0-67-g2a8cb35`...), `metrics.image.repository: ghcr.io/unxwares/bind-exporter`;
- an official tag or digest (`image.tag: "9.20"`, a digest of the ISC image; `metrics.image.tag: v0.8.0`): these do
  not exist in the UnxWares repositories, so such a pin runs into `ImagePullBackOff` since 2026.11.5 (named) or
  2026.11.2 (exporter). Fix it by setting `image.repository: docker.io/internetsystemsconsortium/bind9` (the chart
  then keeps the pods on amd64 nodes, see [Scheduling](#scheduling)) or
  `metrics.image.repository: docker.io/prometheuscommunity/bind-exporter`.

```yaml
image:
  repository: ghcr.io/unxwares/bind9
  tag: 9.20.31-20261201
```

### To 2026.11.6

- **BIND 9.20.31** (`appVersion`, default image `ghcr.io/unxwares/bind9:9.20.31`): bug fixes, no CVE, no change to the
  configuration, paths or user. named now logs a deprecation warning for `nxdomain-redirect` and `type redirect`
  zones, and for a `dnssec-policy` whose `nsec3param` sets a non-zero `salt-length`; with `minimal-any yes;`, ANY
  answers over TCP are now minimized as over UDP. To stay on the previous release, set `image.tag: "9.20.30"` with
  `image.repository: ghcr.io/unxwares/bind9`.
- **Exporter**: `ghcr.io/unxwares/bind-exporter:0.8.0-67-g2a8cb35` (master at `2a8cb35`). The metrics, flags and
  port are unchanged. `metrics.image.tag: 0.8.0-62-gbafd56f` with
  `metrics.image.repository: ghcr.io/unxwares/bind-exporter` keeps the previous build.

### To 2026.11.5

- **Default image**: named now runs `ghcr.io/unxwares/bind9:9.20.30`, BIND built by UnxWares with the build options,
  paths and user (`bind`, uid 53) of the ISC image: `named.conf`, the zone files and the volumes work unchanged. To
  keep the ISC image for named, set `image.repository: docker.io/internetsystemsconsortium/bind9`; to go back to both
  official images, set `imageProvider: upstream`. Values that already set `image.repository` to the ISC image (the
  previous default, written in full) keep it, tagged `9.20`.
- **appVersion** is now the BIND release (`9.20.30`) instead of the branch (`9.20`): the `app.kubernetes.io/version`
  label changes with it.
- **Node architecture**: `nodeSelector` is now empty by default; the chart adds `kubernetes.io/arch: amd64` itself
  when named runs the ISC image. Pods running the UnxWares image may now be scheduled on arm64 nodes. A
  `kubernetes.io/arch: null` key in your values, which removed the previous default, is left out.

### To 2026.11.3

- **preStop hook**: pods keep answering for 5 s after they are asked to stop, so they take 5 s longer to go away
  (see [Shutdown and rolling updates](#shutdown-and-rolling-updates)). `preStopSleepSeconds: 0` restores the previous
  behavior. `terminationGracePeriodSeconds` (30, the Kubernetes default) is now set by the chart and must stay
  greater than the sleep.

### To 2026.11.2

- **named runs as uid 53 from the start**: no more `-u bind`, no capability, and the pod sets the sysctl
  `net.ipv4.ip_unprivileged_port_start=53`. If you override `podSecurityContext` or `securityContext`, start from the
  new defaults and keep `runAsUser: 53` and the sysctl. Files that named wrote in a persistent volume already belong to
  uid 53. If your cluster rejects the sysctl, see [Security](#security).
- **Admin Service**: the `metrics` and `rndc` ports moved from `<fullname>` to `<fullname>-admin`. The ServiceMonitor
  follows; update any other scrape configuration or client that used `<fullname>:9119` or `<fullname>:953`.
  `service.ports.rndcNodePort` and `service.ports.metricsNodePort` now apply to the admin Service, when
  `adminService.type` is `NodePort` or `LoadBalancer`.
- **Exporter image**: `metrics.image.repository` and `metrics.image.tag` are now empty by default and follow
  `imageProvider` (`unxwares`: `ghcr.io/unxwares/bind-exporter`). If you set `metrics.image.tag` (for example
  `v0.8.0`), also set `imageProvider: upstream` or `metrics.image.repository`: the UnxWares image has its own tags.
- **Node architecture**: `nodeSelector` now defaults to `kubernetes.io/arch: amd64`. Pods that ran on other nodes
  could not start anyway (the ISC image is amd64 only); with your own multi-architecture image, set
  `nodeSelector.kubernetes.io/arch: null`.

### To 2026.10.2

- **Exporter image**: `metrics.image.tag` now defaults to the `master` build of bind_exporter of 2026-10-14, pinned
  by digest (the exporter code of `v0.8.0`, built with a current Go toolchain). Set `metrics.image.tag: v0.8.0` to
  keep the release.

### To 2026.10.1

- **Image**: the default tag is now `9.20`, ISC's current stable (ESV) branch. `9.21` is the development branch;
  set `image.tag: "9.21"` to keep it.
- **Privileges**: named now runs as `bind` (uid 53) after binding port 53. Files in an existing `/var/lib/bind` volume
  are made group-accessible through `fsGroup: 53`. If you set custom `podSecurityContext`/`securityContext` values,
  compare them with the new defaults.
- **Working directory**: named runs from `/var/cache/bind` (emptyDir). Make sure your `options` use
  `directory "/var/cache/bind";` and that writable files (journals, keys) live under `/var/lib/bind`.
- **rndc** is no longer exposed by the Service: set `service.exposeRndc: true` if you need it.
- **ServiceMonitor** now requires `metrics.enabled: true` and is skipped when the Prometheus Operator CRD is absent.
  `metrics.serviceMonitor.enabled` now defaults to `false`.

## Troubleshooting

```bash
# Check the configuration and a zone file
kubectl exec -n dns-system deploy/my-dns-bind9 -c bind9 -- named-checkconf /etc/bind/named.conf
kubectl exec -n dns-system deploy/my-dns-bind9 -c bind9 -- named-checkzone example.com /etc/bind/example-com.zone

# Query the server
kubectl exec -n dns-system deploy/my-dns-bind9 -c bind9 -- dig @127.0.0.1 www.example.com

# Events, and the logs of a crashing pod
kubectl describe pod -n dns-system -l app.kubernetes.io/instance=my-dns
kubectl logs -n dns-system deploy/my-dns-bind9 -c bind9 --previous
```

- **`the working directory is not writable`**: add `directory "/var/cache/bind";` to `options`.
- **`permission denied` on files under /var/lib/bind**: the files must be readable/writable by uid or gid 53.
- **`permission denied` or `read-only file system` when named writes a zone or a journal**: the zone file is under
  `/etc/bind`, which is read-only. Move the zones that named writes to `/var/lib/bind`.
- **`exec format error`**: the pod runs the ISC image (amd64 only) on an arm64 node. Do not set
  `nodeSelector.kubernetes.io/arch` to another architecture with the ISC image, or use the UnxWares image.
- **Pod `Pending` with no amd64 node**: with the ISC image the pods need an amd64 node, see
  [Requirements](#requirements); the UnxWares image also runs on arm64.
- **`forbidden sysctl` or the pod is rejected by a policy engine**: allow `net.ipv4.ip_unprivileged_port_start`, or
  use the root mode of [Security](#security).
- **named runs but does not answer, `creating IPv4 interface eth0 failed` in the logs**: named could not bind port
  53. The sysctl `net.ipv4.ip_unprivileged_port_start=53` is missing from `podSecurityContext` (overridden values?).
- **Probes fail while named runs**: `listen-on` does not include `127.0.0.1`. Use `any` or add `127.0.0.1`.
- **Pod `Pending`**: the PVC is not bound (no default StorageClass: set `persistence.storageClass`), or several
  replicas share a `ReadWriteOnce` volume.
- **The load balancer stays `<pending>`**: your provider may not support UDP, or UDP and TCP in the same Service.
  Check the events with `kubectl describe svc -n dns-system my-dns-bind9`.
- **External clients get REFUSED, or everybody gets recursion**: named sees node addresses. Set
  `service.externalTrafficPolicy: Local`.
- **No metrics**: check `kubectl logs -n dns-system deploy/my-dns-bind9 -c bind9-exporter`, that `named.conf` starts
  with the `statistics-channels` block, that your scrape configuration targets the admin Service
  (`my-dns-bind9-admin`), and that Prometheus is allowed in `networkPolicy.adminAllowedFrom` when the NetworkPolicy is
  enabled. No ServiceMonitor is created without `metrics.enabled` or without the Prometheus Operator
  CRD.

## Uninstalling

```bash
helm uninstall my-dns -n dns-system
```

Everything is deleted except the PVC `<fullname>-pvc` created with `persistence.enabled`, which carries
`helm.sh/resource-policy: keep`. A claim given through `persistence.existingClaim` and the Secrets you created
yourself (keys) are not managed by the chart and stay too. To delete the data deliberately:

```bash
kubectl delete pvc -n dns-system my-dns-bind9-pvc
```

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| adminService.annotations | object | `{}` | Admin Service annotations. |
| adminService.type | string | `"ClusterIP"` | Admin Service type. Keep it internal: rndc and the metrics are administrative ports. |
| affinity | object | `{}` | Affinity rules. |
| autoscaling.enabled | bool | `false` | Enable the HorizontalPodAutoscaler (static zones only: no persistence). |
| autoscaling.maxReplicas | int | `10` | Maximum number of replicas. |
| autoscaling.minReplicas | int | `1` | Minimum number of replicas. |
| autoscaling.targetCPUUtilizationPercentage | int | `80` | Target average CPU utilization (%). |
| autoscaling.targetMemoryUtilizationPercentage | string | `nil` | Target average memory utilization (%). Empty: no memory target. |
| bind.args | list | `[]` | Extra arguments passed to named (after `-g`). |
| bind.namedConf | string | `"options {\n  directory \"/var/cache/bind\";\n  listen-on { any; };\n  listen-on-v6 { any; };\n  // Authoritative only: no recursion, no zone transfers unless allowed per zone.\n  recursion no;\n  allow-transfer { none; };\n  // Do not reveal the version in CH TXT version.bind queries.\n  version none;\n};\n# zone \"example.com\" {\n#   type primary;\n#   file \"/etc/bind/example-com.zone\";\n# };\n"` | named.conf content. The default is a minimal authoritative-only server: add your zones (see `bind.zones`). Keep `directory "/var/cache/bind";`: it is the only writable working directory. https://bind9.readthedocs.io/en/stable/reference.html |
| bind.zones | object | `{}` | Zone files, mounted as `/etc/bind/<key>.zone`. |
| fullnameOverride | string | `""` | Override the full resource names. |
| image.digest | string | `""` | Image digest (`sha256:...`). When set, it takes precedence over the tag. Set `repository` with it. |
| image.pullPolicy | string | `"IfNotPresent"` | Image pull policy. |
| image.repository | string | `""` | Bind9 image repository. Empty: `ghcr.io/unxwares/bind9` or `docker.io/internetsystemsconsortium/bind9`, from `imageProvider`. Set it with any `tag` or `digest`: without it, they follow `imageProvider` (deprecated), and select the ISC image in chart releases published from 2026-12-30 on (see Deprecations in the README). |
| image.tag | string | `""` | Image tag. Empty: the chart appVersion (`9.20.31`, the BIND release) for the UnxWares image, its branch (`9.20`, which ISC moves to each patch release) for the ISC image (a repository ending in `internetsystemsconsortium/bind9`). `9.21` is ISC's development branch. Set `repository` with it. |
| imageProvider | string | `"unxwares"` | Images used when `image.repository` and `metrics.image.repository` are empty. `unxwares`: `ghcr.io/unxwares/bind9`, BIND built by UnxWares from the signed ISC release tarball with the build options, paths and user (`bind`, uid 53) of the official image, and `ghcr.io/unxwares/bind-exporter`, bind_exporter built from its sources (master branch, current Go toolchain and golang.org/x modules) on a distroless base, both rebuilt twice a week on current bases and published for amd64 and arm64 (https://github.com/UnxWares/helm/tree/main/images). `upstream`: the official ISC image `docker.io/internetsystemsconsortium/bind9` (linux/amd64 only, see `nodeSelector`) and the Prometheus community image `docker.io/prometheuscommunity/bind-exporter`. |
| imagePullSecrets | list | `[]` | Secrets for pulling images from a private registry. |
| livenessProbe | object | `{"exec":{"command":["dig","+time=2","+tries=1","@127.0.0.1","version.bind","txt","chaos"]},"initialDelaySeconds":10,"periodSeconds":15,"timeoutSeconds":5}` | Liveness probe (dig exits 0 as soon as the server answers, whatever the answer). |
| metrics.enabled | bool | `false` | Run the Prometheus bind_exporter sidecar (reads the statistics channel on 127.0.0.1:8053). |
| metrics.image.digest | string | `""` | Exporter image digest (takes precedence over the tag). Set `repository` with it. |
| metrics.image.pullPolicy | string | `"IfNotPresent"` | Exporter image pull policy. |
| metrics.image.repository | string | `""` | Exporter image repository. Empty: `ghcr.io/unxwares/bind-exporter` or `docker.io/prometheuscommunity/bind-exporter`, from `imageProvider`. Set it with any `tag` or `digest`: without it, they follow `imageProvider` (deprecated), and select the Prometheus community image in chart releases published from 2026-12-30 on (see Deprecations in the README). |
| metrics.image.tag | string | `""` | Exporter image tag. Empty: `0.8.0-67-g2a8cb35` (unxwares: the master commit 2a8cb35, 67 commits after v0.8.0) or `master@sha256:a1f46e6abf8d284a158a1ba0e3275bc2e17f9119ec227f18bdb20019d24b3bcf` (upstream: the master build of 2026-10-14, pinned by digest). v0.8.0, the latest release (November 2024), was built with an old Go toolchain. Set `repository` with it. |
| metrics.livenessProbe | object | `{"failureThreshold":3,"httpGet":{"path":"/","port":"metrics","scheme":"HTTP"},"periodSeconds":10,"successThreshold":1,"timeoutSeconds":1}` | Exporter liveness probe. |
| metrics.readinessProbe | object | `{"failureThreshold":3,"httpGet":{"path":"/","port":"metrics","scheme":"HTTP"},"periodSeconds":10,"successThreshold":1,"timeoutSeconds":1}` | Exporter readiness probe. |
| metrics.resources | object | `{"limits":{"memory":"128Mi"},"requests":{"cpu":"10m","memory":"32Mi"}}` | Exporter resources. |
| metrics.securityContext | object | `{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"readOnlyRootFilesystem":true,"runAsGroup":65534,"runAsNonRoot":true,"runAsUser":65534}` | Exporter security context (both images run as `nobody`). |
| metrics.serviceMonitor.enabled | bool | `false` | Create a Prometheus Operator ServiceMonitor on the admin Service (requires `metrics.enabled`; rendered only when the CRD exists). |
| metrics.serviceMonitor.endpoints | list | `[{"port":"metrics","scheme":"http"}]` | ServiceMonitor endpoints. |
| metrics.serviceMonitor.labels | object | `{}` | Extra ServiceMonitor labels (e.g. `release: kube-prometheus-stack`). |
| metrics.statsGroups | list | `["server","view"]` | Statistics groups to collect (`tasks` is deprecated since bind_exporter 0.8.0). |
| nameOverride | string | `""` | Override the chart name. |
| networkPolicy.adminAllowedFrom | list | `[]` | Peers allowed to reach rndc and metrics (e.g. your Prometheus namespace). |
| networkPolicy.enabled | bool | `false` | Create a NetworkPolicy: DNS stays open, rndc and metrics only accept the peers below. |
| nodeSelector | object | `{}` | Node selector of the pods and of the `helm test` pod. When named runs the ISC image (a repository ending in `internetsystemsconsortium/bind9`, as with `imageProvider: upstream`), published for linux/amd64 only, the chart adds `kubernetes.io/arch: amd64` unless this map sets `kubernetes.io/arch`. The UnxWares image runs on amd64 and arm64. |
| persistence.accessMode | string | `"ReadWriteOnce"` | Access mode. |
| persistence.emptyDirSizeLimit | string | `""` | Size limit of the emptyDir used when persistence is disabled. |
| persistence.enabled | bool | `false` | Persist /var/lib/bind in a PVC. Without it an emptyDir is used. |
| persistence.existingClaim | string | `""` | Use an existing PVC. |
| persistence.size | string | `"1Gi"` | Volume size. |
| persistence.storageClass | string | `""` | Storage class (empty uses the cluster default). |
| podAnnotations | object | `{}` | Pod annotations. |
| podDisruptionBudget.enabled | bool | `false` | Create a PodDisruptionBudget (useful with 2+ replicas). |
| podDisruptionBudget.maxUnavailable | string | `nil` | Maximum unavailable pods (used instead of minAvailable when set). |
| podDisruptionBudget.minAvailable | int | `1` | Minimum available pods. |
| podLabels | object | `{}` | Pod labels. |
| podSecurityContext | object | `{"fsGroup":53,"fsGroupChangePolicy":"OnRootMismatch","runAsGroup":53,"runAsNonRoot":true,"runAsUser":53,"seccompProfile":{"type":"RuntimeDefault"},"sysctls":[{"name":"net.ipv4.ip_unprivileged_port_start","value":"53"}]}` | Pod security context. named runs as the `bind` user of the image (uid 53) from the start, without any capability: the `net.ipv4.ip_unprivileged_port_start` sysctl (a safe sysctl, allowed by the `restricted` Pod Security Standard) lets it bind port 53 in the pod's network namespace. Keep the sysctl if you override this value. |
| preStopSleepSeconds | int | `5` | Seconds named keeps answering after its pod is marked for deletion, before it gets SIGTERM (preStop hook). The pod leaves the Service endpoints while it stops: without this delay, queries still routed to it during a rolling update or a drain are refused. 0 removes the hook. The hook uses the `sleep` action on Kubernetes 1.30 and later, and runs `sleep` from the image on older clusters. |
| priorityClassName | string | `""` | Priority class of the pods. |
| readinessProbe | object | `{"exec":{"command":["dig","+time=2","+tries=1","@127.0.0.1","version.bind","txt","chaos"]},"initialDelaySeconds":5,"periodSeconds":10,"timeoutSeconds":5}` | Readiness probe. |
| replicaCount | int | `1` | Number of Bind9 replicas. With `persistence.enabled` and a ReadWriteOnce volume, keep 1. |
| resources | object | `{"limits":{"memory":"512Mi"},"requests":{"cpu":"50m","memory":"64Mi"}}` | Bind9 container resources. |
| securityContext | object | `{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"readOnlyRootFilesystem":true}` | Bind9 container security context: every capability dropped, read-only root filesystem. |
| service.annotations | object | `{}` | Service annotations (e.g. MetalLB or cloud load balancer settings). |
| service.enabled | bool | `true` | Create the DNS service. |
| service.exposeRndc | bool | `false` | Expose the rndc control port through the admin Service (`adminService`), never the DNS Service. Off by default: rndc is an administrative channel. |
| service.externalTrafficPolicy | string | `""` | `Local` preserves client source IPs (needed by ACLs such as allow-transfer). |
| service.loadBalancerIP | string | `""` | Load balancer IP, when supported by the provider. |
| service.loadBalancerSourceRanges | list | `[]` | Source ranges allowed by the load balancer. |
| service.ports.dnsTcp | int | `53` | DNS TCP port. |
| service.ports.dnsTcpNodePort | string | `nil` | NodePort for DNS over TCP. |
| service.ports.dnsUdp | int | `53` | DNS UDP port. |
| service.ports.dnsUdpNodePort | string | `nil` | NodePort for DNS over UDP. |
| service.ports.metrics | int | `9119` | Prometheus exporter port, in the pod and on the admin Service. |
| service.ports.metricsNodePort | string | `nil` | NodePort for the metrics port, when `adminService.type` is NodePort or LoadBalancer. |
| service.ports.rndc | int | `953` | rndc port of the admin Service (only with `service.exposeRndc`). |
| service.ports.rndcNodePort | string | `nil` | NodePort for rndc, when `adminService.type` is NodePort or LoadBalancer. |
| service.type | string | `"ClusterIP"` | Service type. |
| serviceAccount.annotations | object | `{}` | Service account annotations. |
| serviceAccount.automount | bool | `false` | Bind9 never talks to the Kubernetes API: the token is not mounted. |
| serviceAccount.create | bool | `true` | Create a dedicated service account. |
| serviceAccount.name | string | `""` | Service account name (generated when empty). |
| terminationGracePeriodSeconds | int | `30` | Grace period of the pods: the preStop sleep, then the time named has to stop after SIGTERM. Must be greater than `preStopSleepSeconds`. |
| tolerations | list | `[]` | Tolerations. |
| topologySpreadConstraints | list | `[]` | Topology spread constraints. |
| volumeMounts | list | `[]` | Additional volumeMounts on the Bind9 container. |
| volumes | list | `[]` | Additional volumes on the pod. |

## License

The chart is released under the MIT license. BIND 9 is licensed under the MPL-2.0.

## Credits

See [CREDITS.md](CREDITS.md). Thanks to Pierre Gindraud ([@Turgon37](https://github.com/Turgon37)) and
Kostiantyn Astakhov ([@kastakhov](https://github.com/kastakhov)) for their contributions.
