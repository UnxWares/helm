#!/usr/bin/env bash
# shellcheck disable=SC2016 # the $names in single quotes are jq variables
# End-to-end check of a fresh kener release, through its Service: the container runs the Kener release of the chart;
# the first account signs up (and only the first one), logs in, creates an API key, creates an HTTP monitor through
# the REST API and puts it on a status page; the monitor then runs from the background queue (bundled Valkey) and the
# status page and badge show it UP. An incident that is not global and only affects a hidden monitor stays off the
# public events and its page answers 404 (Kener 4.2.2), until it is made global. Custom
# monitor eval code runs in the Kener sandbox (a QuickJS process per check, inside the hardened Kener container): its
# result is recorded, and evals that read the environment or loop forever are stopped without Kener restarting; the
# memory of Kener and of its eval processes is printed. Also checks that the API refuses requests without a valid
# key, that Valkey refuses commands without its password and, when the release has NetworkPolicies, that another pod
# reaches Kener but not Valkey.
#
# Run it again with "after-reinstall" once the release was uninstalled and installed again: the account, the API key
# and the monitor must have survived (kept PVC and Secret).
#
# usage: kener-e2e.sh <namespace> <release> [after-reinstall]
set -euo pipefail

NAMESPACE=$1
RELEASE=$2
PHASE=${3:-first}
PORT=15214
# Scratch files stay in a fresh temporary directory: nothing is deleted.
WORK=$(mktemp -d)
JAR=$WORK/cookies
cleanup() {
  [ -n "${FORWARD_PID:-}" ] && kill "$FORWARD_PID" 2>/dev/null
  # The sampler may have stopped already: a failed kill must not fail the script (set -e applies here too).
  [ -n "${SAMPLER_PID:-}" ] && { kill "$SAMPLER_PID" 2>/dev/null || true; }
  [ -n "${PROBE:-}" ] && kubectl -n "$NAMESPACE" delete pod "$PROBE" --wait=false >/dev/null 2>&1
  true
}
trap cleanup EXIT

# What the memory sampler of the eval checks saw (nothing before they start), printed with the result or the failure.
memory_report() {
  [ -s "$WORK/memory.log" ] || return 0
  # Each line: container memory in bytes, then pid:MiB of Kener (pid 1) and of its child processes (the evals).
  awk -v before="${memory_before:-?}" -v limit="${memory_limit:-none}" '
    { if ($1 > c) c = $1; n = 0
      for (i = 2; i <= NF; i++) { split($i, f, ":"); if (f[1] == 1) { if (f[2] > k) k = f[2] } else { n++; if (f[2] > e) e = f[2] } }
      if (n > m) m = n }
    END { printf "info: Kener container memory (limit %s): %s MiB before the evals, up to %d MiB while they ran; Kener process up to %d MiB, eval processes up to %d at once and %d MiB each\n", limit, before, c / 1048576, k, m, e }' \
    "$WORK/memory.log"
}
fail() { memory_report >&2; echo "FAIL: $*" >&2; exit 1; }
ok() { echo "ok: $*"; }
k() { kubectl -n "$NAMESPACE" "$@"; }
component() { # kind, component: name of the release's resource
  k get "$1" -l "app.kubernetes.io/instance=$RELEASE,app.kubernetes.io/component=$2" -o jsonpath='{.items[0].metadata.name}'
}
kener=$(component deploy web)
env_of() { k get deploy "$kener" -o jsonpath="{.spec.template.spec.containers[0].env[?(@.name==\"$1\")].value}"; }
# SvelteKit refuses form posts whose Origin is not ORIGIN; the base path is compiled into the image.
ORIGIN=$(env_of ORIGIN)
BASE="http://127.0.0.1:$PORT$(env_of KENER_BASE_PATH)"
# Form action of the sign-in page, answered in JSON like the web application does.
form() { # action, then name=value fields
  local action=$1 field fields=()
  shift
  for field in "$@"; do fields+=(--data-urlencode "$field"); done
  curl -sS -b "$JAR" -c "$JAR" -H "Origin: $ORIGIN" -H 'accept: application/json' "${fields[@]}" \
    "$BASE/account/signin?/$action"
}
api() { # method, path, [JSON body]: REST API with the key
  curl -sS -X "$1" -H "authorization: Bearer $KEY" -H 'content-type: application/json' ${3:+--data "$3"} \
    -w '\n%{http_code}' "$BASE/api/v4$2"
}
expect_status() { # expected status, description; reads "body\nstatus" on stdin, prints the body
  local out status
  out=$(cat)
  status=${out##*$'\n'}
  [ "$status" = "$1" ] || fail "$2: HTTP $status, expected $1: ${out%$'\n'*}"
  printf '%s\n' "${out%$'\n'*}"
}

service=$(component svc web)
service_port=$(k get svc "$service" -o jsonpath='{.spec.ports[0].port}')
kubectl -n "$NAMESPACE" port-forward "svc/$service" "$PORT:$service_port" >"$WORK/forward.log" 2>&1 &
FORWARD_PID=$!
for _ in $(seq 60); do
  curl -sf "$BASE/healthcheck" >/dev/null && break
  sleep 1
done
kill -0 "$FORWARD_PID" 2>/dev/null || fail "port-forward to $service: $(cat "$WORK/forward.log")"
health=$(curl -sS "$BASE/healthcheck?strict=1")
[ "$(jq -r '.db and .redis' <<<"$health")" = true ] || fail "the strict health check reports a dependency down: $health"
ok "Kener answers and reaches its database and Redis ($health)"

# The image runs the Kener release of the chart (app.kubernetes.io/version is the chart appVersion).
expected=$(k get deploy "$kener" -o jsonpath='{.metadata.labels.app\.kubernetes\.io/version}')
running=$(k exec "deploy/$kener" -- node -p 'require("/app/package.json").version')
[ "$running" = "$expected" ] || fail "the container runs Kener $running, the chart deploys $expected"
image=$(k get deploy "$kener" -o jsonpath='{.spec.template.spec.containers[0].image}')
kit=$(k exec "deploy/$kener" -- node -p 'require("/app/node_modules/@sveltejs/kit/package.json").version' 2>/dev/null) || kit=unknown
echo "info: image $image, SvelteKit $kit"
ok "the container runs Kener $running, the release of the chart"

state=$RELEASE-e2e
tag=e2e-self
if [ "$PHASE" = after-reinstall ]; then
  stored() { k get secret "$state" -o "jsonpath={.data.$1}" | base64 -d; }
  email=$(stored email)
  KEY=$(stored api-key)
  [ "$(form login "email=$email" "password=$(stored password)" | jq -r .type)" = redirect ] ||
    fail "the account does not log in after the reinstall"
  ok "the account logs in again with the same password (database kept)"
  [ "$(api GET "/monitors/$tag" | expect_status 200 "the monitor with the old API key" | jq -r .monitor.tag)" = "$tag" ] ||
    fail "the monitor is not found with the old API key"
  ok "the API key created before the reinstall still works (KENER_SECRET_KEY kept)"
  echo "All end-to-end checks passed"
  exit 0
fi

email=e2e-admin@example.test
password="E2e-$(head -c 12 /dev/urandom | base64 | tr -d '/+=')"
signup=$(form signup "name=E2E admin" "email=$email" "password=$password")
[ "$(jq -r .type <<<"$signup")" = redirect ] || fail "sign-up of the first account: $signup"
second=$(: >"$JAR"; form signup "name=Intruder" "email=intruder@example.test" "password=$password")
[ "$(jq -r .type <<<"$second")" = failure ] || fail "a second account could sign up from the public page: $second"
ok "the first account signs up, a second one is refused"

: >"$JAR"
[ "$(form login "email=$email" "password=wrong-$password" | jq -r .type)" = failure ] || fail "a wrong password logs in"
login=$(form login "email=$email" "password=$password")
[ "$(jq -r .type <<<"$login")" = redirect ] || fail "login: $login"
grep -q 'kener-user' "$JAR" || fail "login set no session cookie"
ok "the account logs in, not with a wrong password"

KEY=$(curl -sS -b "$JAR" -H "Origin: $ORIGIN" -H 'content-type: application/json' \
  --data '{"action": "createNewApiKey", "data": {"name": "e2e"}}' "$BASE/manage/api" | jq -r '.apiKey // empty')
[ -n "$KEY" ] || fail "no API key was created"
for path in /api/v4/monitors /%61pi/v4/monitors; do
  code=$(curl -sS -o /dev/null -w '%{http_code}' "$BASE$path")
  [ "$code" = 401 ] || [ "$code" = 404 ] || fail "$path answers $code without an API key"
done
code=$(curl -sS -o /dev/null -w '%{http_code}' -H "authorization: Bearer wrong-$KEY" "$BASE/api/v4/monitors")
[ "$code" = 401 ] || fail "the API answers $code with a wrong key"
ok "an API key is created; the API refuses requests without a valid key"

# The monitor probes Kener itself, through its Service: it runs every minute in the background queue.
monitor=$(jq -n --arg tag "$tag" --arg url "http://$service:$service_port$(env_of KENER_BASE_PATH)/healthcheck" \
  '{tag: $tag, name: "E2E self check", monitor_type: "API", cron: "* * * * *",
    type_data: {url: $url, method: "GET", timeout: 5000, headers: [], body: ""}}')
api POST /monitors "$monitor" | expect_status 201 "monitor creation" >/dev/null
page=$(jq -n --arg tag "$tag" '{page_path: "e2e", page_title: "E2E", page_header: "E2E status", monitors: [$tag]}')
api POST /pages "$page" | expect_status 201 "status page creation" >/dev/null
ok "a monitor and a status page are created through the REST API"

# Since Kener 4.2, monitor eval code runs in a sandbox: QuickJS compiled to WebAssembly, in a new Node.js process that
# Kener starts inside its own container (same uid, read-only root filesystem, no capability) for each check. These
# monitors probe the strict health check of Kener; their evals run in the same minute as the monitor above.
eval_monitor() { # tag, eval code
  jq -n --arg tag "$1" --arg eval "$2" \
    --arg url "http://$service:$service_port$(env_of KENER_BASE_PATH)/healthcheck?strict=1" \
    '{tag: $tag, name: $tag, monitor_type: "API", cron: "* * * * *",
      type_data: {url: $url, method: "GET", timeout: 5000, headers: [], body: "", eval: $eval}}'
}
# DEGRADED and 4242 come from the eval itself, only when no Node.js global is in its reach (Kener 4.1 ran evals in
# its own process, where they all were). The default eval would record UP with the measured latency.
sandboxed='async function (statusCode, responseTime, responseRaw) {
  const nodeGlobals = [typeof process, typeof require, typeof fetch, typeof Buffer].filter((type) => type !== "undefined");
  const health = JSON.parse(responseRaw);
  const healthy = statusCode === 200 && health.db === true && health.redis === true;
  return { status: nodeGlobals.length === 0 && healthy ? "DEGRADED" : "DOWN", latency: 4242 };
}'
# Each of these must be stopped: the stored error of its checks contains the given message. No eval exhausts its
# memory here: Kener 4.2.1 does not hold the eval process to the 256 MB of its QuickJS engine (an eval that keeps
# allocating 16 MiB typed arrays grew its process past 1.7 GiB, and the container was OOM-killed with 1Gi and 2Gi
# limits alike), see "Monitor eval code" in the chart README.
stopped_tags=(e2e-eval-env e2e-eval-loop)
declare -A stopped=(
  [e2e-eval-env]="Eval error: 'process' is not defined"
  [e2e-eval-loop]="Eval error: Timed out after 10000 ms"
)
declare -A stopped_eval=(
  [e2e-eval-env]='async function () { return { status: process.env.KENER_SECRET_KEY ? "UP" : "DEGRADED", latency: 1 }; }'
  [e2e-eval-loop]='async function () { for (;;) {} }'
)
# Memory of the Kener container (cgroup v2, in its own cgroup namespace) and of the Kener process (pid 1), sampled
# while the evals run.
cgroup_mib() { k exec "deploy/$kener" -- cat "/sys/fs/cgroup/$1" | awk '{ printf "%d", $1 / 1048576 }'; }
memory_limit=$(k get deploy "$kener" -o jsonpath='{.spec.template.spec.containers[0].resources.limits.memory}')
memory_before=$(cgroup_mib memory.current 2>/dev/null) || memory_before=unknown
k exec "deploy/$kener" -- sh -c 'while :; do
    echo "$(cat /sys/fs/cgroup/memory.current)$(cat /proc/[0-9]*/status 2>/dev/null | awk "/^Pid:/ { id = \$2 }
      /^PPid:/ { parent = \$2 } /^VmRSS:/ && (id == 1 || parent == 1) { printf \" %s:%d\", id, \$2 / 1024 }")"
    sleep 0.1; done' >"$WORK/memory.log" 2>/dev/null &
SAMPLER_PID=$!
api POST /monitors "$(eval_monitor e2e-eval "$sandboxed")" | expect_status 201 "creation of e2e-eval" >/dev/null
for eval_tag in "${stopped_tags[@]}"; do
  api POST /monitors "$(eval_monitor "$eval_tag" "${stopped_eval[$eval_tag]}")" |
    expect_status 201 "creation of $eval_tag" >/dev/null
done
ok "monitors with custom eval code are created through the REST API"

status=""
for _ in $(seq 36); do
  now=$(date +%s)
  status=$(api GET "/monitors/$tag/data?start_ts=$((now - 600))&end_ts=$((now + 60))" | expect_status 200 "monitor data" |
    jq -r '[.data[] | select(.type == "REALTIME")] | last | .status // empty')
  [ -n "$status" ] && break
  sleep 5
done
[ "$status" = UP ] || fail "the monitor did not record an UP check within 3 minutes (last: ${status:-none})"
ok "the monitor ran from the queue and recorded UP"

curl -sSf "$BASE/e2e" >"$WORK/page.html"
if ! grep -qF "monitorTags:[\"$tag\"]" "$WORK/page.html" || ! grep -q "All Systems Operational" "$WORK/page.html"; then
  fail "the status page does not list the monitor as operational"
fi
curl -sSf "$BASE/monitors/$tag" >"$WORK/monitor.html"
grep -q "E2E self check" "$WORK/monitor.html" || fail "the monitor page does not answer"
curl -sSf "$BASE/badge/$tag/status" >"$WORK/badge.svg"
grep -q "E2E self check: Operational" "$WORK/badge.svg" || fail "the status badge does not say Operational"
ok "the public status page lists the monitor as operational, its page and badge answer"

# Kener 4.2.2 (GHSA-p3wv-2j35-3hq9): an incident that is not global and only affects hidden monitors stays off the
# public site. The incident is created in the dashboard (the REST API only creates global ones) on a hidden, inactive
# monitor, checked without a session, then made global (it shows) and deleted.
manage() { # action, JSON data: dashboard API, with the session of the account
  curl -sS -b "$JAR" -H "Origin: $ORIGIN" -H 'content-type: application/json' \
    --data "$(jq -n --arg action "$1" --argjson data "$2" '{action: $action, data: $data}')" "$BASE/manage/api"
}
public_incident() { # prints "<HTTP status of the incident page> <listed in the public events of the month>"
  local now listed
  now=$(date +%s)
  listed=$(curl -sS -H 'content-type: application/json' \
    --data "$(jq -n --argjson from "$((now - 86400))" --argjson to "$((now + 86400))" '{start_ts: $from, end_ts: $to}')" \
    "$BASE/dashboard-apis/events-by-month" | jq --argjson id "$incident_id" '[.incidents[]? | .id] | index($id) != null')
  echo "$(curl -sS -o /dev/null -w '%{http_code}' "$BASE/incidents/$incident_id") $listed"
}
hidden=$(jq -n --arg url "http://$service:$service_port$(env_of KENER_BASE_PATH)/healthcheck" \
  '{tag: "e2e-hidden", name: "E2E hidden", monitor_type: "API", cron: "* * * * *", status: "INACTIVE", is_hidden: "YES",
    type_data: {url: $url, method: "GET", timeout: 5000, headers: [], body: ""}}')
api POST /monitors "$hidden" | expect_status 201 "creation of a hidden monitor" >/dev/null
incident=$(manage createIncident "$(jq -n --argjson ts "$(date +%s)" \
  '{title: "E2E incident of a hidden monitor", start_date_time: $ts, is_global: "NO"}')")
incident_id=$(jq -r '.incident_id // empty' <<<"$incident")
[ -n "$incident_id" ] || fail "the dashboard did not create the incident: $incident"
manage addMonitor "$(jq -n --argjson id "$incident_id" '{incident_id: $id, monitor_tag: "e2e-hidden", monitor_impact: "DOWN"}')" |
  jq -e 'type == "array"' >/dev/null || fail "the hidden monitor was not added to the incident"
seen=$(public_incident)
[ "$seen" = "404 false" ] ||
  fail "an incident of a hidden monitor only is public (incident page, listed in the events: $seen, expected 404 false)"
manage updateIncident "$(jq -n --argjson id "$incident_id" '{id: $id, is_global: "YES"}')" >/dev/null
seen=$(public_incident)
[ "$seen" = "200 true" ] || fail "the incident made global is not public (incident page, listed in the events: $seen)"
manage deleteIncident "$(jq -n --argjson id "$incident_id" '{incident_id: $id}')" | jq -e '.success == true' >/dev/null ||
  fail "the incident was not deleted"
ok "an incident that only affects a hidden monitor stays off the public events and pages, and shows once global"

wait_check() { # tag: sets $check to "<type> <status> <latency>" of the latest check, waiting up to 3 minutes
  local now
  check=""
  for _ in $(seq 36); do
    now=$(date +%s)
    check=$(api GET "/monitors/$1/data?start_ts=$((now - 600))&end_ts=$((now + 60))" |
      expect_status 200 "data of $1" | jq -r '.data | last // empty | "\(.type) \(.status) \(.latency)"')
    [ -n "$check" ] && return 0
    sleep 5
  done
}
last_error() { # tag: error message of the latest check, as the dashboard shows it
  curl -sS -b "$JAR" -H "Origin: $ORIGIN" -H 'content-type: application/json' \
    --data "$(jq -n --arg tag "$1" '{action: "getMonitoringDataPaginated", data: {page: 1, limit: 1, monitor_tag: $tag}}')" \
    "$BASE/manage/api" | jq -r '.data[0].error_message // empty'
}

wait_check e2e-eval
[ "$check" = "REALTIME DEGRADED 4242" ] ||
  fail "the custom eval did not record its own result from the sandbox (latest check: ${check:-none})"
ok "custom eval code runs in the sandbox, without process, require, fetch or Buffer, and records its own status and latency"

for eval_tag in "${stopped_tags[@]}"; do
  wait_check "$eval_tag"
  [ "${check% *}" = "ERROR DOWN" ] || fail "the eval of $eval_tag was not stopped (latest check: ${check:-none})"
  error=$(last_error "$eval_tag")
  [[ $error == *"${stopped[$eval_tag]}"* ]] ||
    fail "the eval of $eval_tag was stopped with '${error:-no error}', expected '${stopped[$eval_tag]}'"
  # Removed: they would keep using CPU and memory every minute until the end of the test.
  api DELETE "/monitors/$eval_tag" | expect_status 200 "deletion of $eval_tag" >/dev/null
done
kill "$SAMPLER_PID" 2>/dev/null || true
restarts=$(k get pods -l "app.kubernetes.io/instance=$RELEASE,app.kubernetes.io/component=web" \
  -o jsonpath='{.items[*].status.containerStatuses[*].restartCount}')
[ "$restarts" = 0 ] || fail "the Kener container restarted during the eval checks (restart count: ${restarts:-none})"
memory_report
peak=$(cgroup_mib memory.peak 2>/dev/null) || peak=unknown
echo "info: memory peak of the Kener container since it started: $peak MiB"
ok "evals that read process.env or loop forever are stopped (DOWN with the sandbox error), and Kener does not restart"

valkey=$(component deploy redis 2>/dev/null || true)
if [ -n "$valkey" ]; then
  noauth=$(k exec "deploy/$valkey" -- sh -c 'env -u VALKEYCLI_AUTH valkey-cli -h 127.0.0.1 ping' 2>&1 || true)
  grep -q NOAUTH <<<"$noauth" || fail "Valkey answers without its password: $noauth"
  ok "Valkey refuses commands without its password"
fi

if [ -n "$valkey" ] && [ -n "$(k get networkpolicy -l "app.kubernetes.io/instance=$RELEASE" -o name)" ]; then
  # TCP connection test with Node.js, present in every Kener image: exit 0 when it connects.
  connect='const s = require("net").connect(+process.argv[2], process.argv[1]);
    s.setTimeout(5000, () => process.exit(2)); s.on("connect", () => process.exit(0)); s.on("error", () => process.exit(1));'
  valkey_service=$(component svc redis)
  valkey_port=$(k get svc "$valkey_service" -o jsonpath='{.spec.ports[0].port}')
  k exec "deploy/$kener" -- node -e "$connect" "$valkey_service" "$valkey_port" || fail "Kener cannot reach Valkey"
  PROBE=$RELEASE-e2e-probe
  k run "$PROBE" --image="$(k get deploy "$kener" -o jsonpath='{.spec.template.spec.containers[0].image}')" \
    --restart=Never --labels=app.kubernetes.io/name=e2e-probe --command -- sleep 300 >/dev/null
  k wait --for=condition=Ready "pod/$PROBE" --timeout=120s >/dev/null
  k exec "$PROBE" -- node -e "$connect" "$service" "$service_port" || fail "another pod cannot reach Kener"
  if k exec "$PROBE" -- node -e "$connect" "$valkey_service" "$valkey_port" 2>/dev/null; then
    fail "another pod reaches Valkey despite the NetworkPolicy"
  fi
  ok "another pod reaches Kener but not Valkey (NetworkPolicy)"
fi

# Kept for the after-reinstall run, outside the release, so that helm uninstall leaves it.
printf '%s' "$email" >"$WORK/email"
printf '%s' "$password" >"$WORK/password"
printf '%s' "$KEY" >"$WORK/api-key"
k create secret generic "$state" --from-file="$WORK/email" --from-file="$WORK/password" \
  --from-file="$WORK/api-key" --dry-run=client -o yaml | k apply -f - >/dev/null

echo "All end-to-end checks passed"
