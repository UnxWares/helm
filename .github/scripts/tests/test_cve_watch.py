"""Unit tests of .github/scripts/cve-watch.py: the OS packages that /etc/apk/world pins, the current build of the base
image that pins them, and the report and rebuild request that follow from them. Trivy, Docker and Helm are replaced by
fixtures: nothing is pulled or scanned.

usage: python3 -m unittest discover -s .github/scripts/tests -v
"""
import contextlib, importlib.util, io, json, os, pathlib, subprocess, tarfile, tempfile, textwrap, unittest
from unittest import mock

SCRIPTS = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("cve_watch", SCRIPTS / "cve-watch.py")
cw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cw)

NGINX_BASE = "docker.io/nginx/nginx-unprivileged:1.30-alpine3.24-slim"
# /etc/apk/world of ghcr.io/unxwares/taiga-front:6.10.3 (amd64), as its nginx-unprivileged slim base leaves it: nginx
# comes from the nginx.org repository, pinned to one version.
NGINX_WORLD = textwrap.dedent("""\
    /bin/sh
    alpine-baselayout
    alpine-keys
    alpine-release
    apk-tools
    busybox
    gettext-envsubst
    libcrypto3
    musl-utils
    nginx=1.30.6-r1
    so:libc.musl-x86_64.so.1
    so:libcrypto.so.3
    so:libpcre2-8.so.0
    so:libssl.so.3
    so:libz.so.1
    tzdata
    """)
# The same base once a new build of its tag pins a fixed nginx.
NGINX_WORLD_FIXED = NGINX_WORLD.replace("nginx=1.30.6-r1", "nginx=1.30.8-r0")
FRONT_DOCKERFILE = textwrap.dedent(f"""\
    FROM docker.io/library/alpine:3.24 AS dist
    ARG VERSION=1.0
    RUN wget -q -O dist.tar.gz https://example.org/dist.tar.gz

    FROM {NGINX_BASE}
    ARG VERSION=1.0
    USER root
    RUN apk upgrade --no-cache
    USER 101
    COPY --from=dist /build/dist /usr/share/nginx/html
    """)


def vuln(pkg="nginx", vid="CVE-2026-0001", severity="CRITICAL", installed="1.30.6-r1", fixed="1.30.8-r0",
         cls="os-pkgs", typ="alpine", **extra):
    return dict({"VulnerabilityID": vid, "PkgName": pkg, "InstalledVersion": installed, "FixedVersion": fixed,
                 "Severity": severity, "Class": cls, "Type": typ}, **extra)


class ParseWorld(unittest.TestCase):
    def test_exact_pin_of_the_nginx_base(self):
        self.assertEqual(cw.parse_world(NGINX_WORLD), {"nginx": ("nginx=1.30.6-r1", "=", "1.30.6-r1")})

    def test_entries_without_a_version_constraint(self):
        world = "busybox\nfoo@edge\n!bar\n.postgresql-rundeps=20261127.120000\n.build-deps\n"
        self.assertEqual(cw.parse_world(world), {})

    def test_operators_and_repository_tags(self):
        world = "a~1.30\nb>=2.1\nc<3\nd@edge=4.0-r1\ne><Q1abcdefghij=\n"
        self.assertEqual(cw.parse_world(world), {
            "a": ("a~1.30", "~", "1.30"), "b": ("b>=2.1", ">=", "2.1"), "c": ("c<3", "<", "3"),
            "d": ("d@edge=4.0-r1", "=", "4.0-r1"), "e": ("e><Q1abcdefghij=", "><", "Q1abcdefghij=")})

    def test_empty(self):
        self.assertEqual(cw.parse_world(""), {})


class ApkAllows(unittest.TestCase):
    def test_exact(self):
        self.assertTrue(cw.apk_allows("=", "1.30.6-r1", "1.30.6-r1"))
        self.assertFalse(cw.apk_allows("=", "1.30.6-r1", "1.30.8-r0"))

    def test_fuzzy_matches_the_leading_components(self):
        self.assertTrue(cw.apk_allows("~", "1.30", "1.30.8-r0"))
        self.assertTrue(cw.apk_allows("~", "1.30.8", "1.30.8-r0"))
        self.assertFalse(cw.apk_allows("~", "1.30", "1.31.0-r0"))
        self.assertFalse(cw.apk_allows("~", "1.3", "1.30.8-r0"))

    def test_ranges(self):
        self.assertTrue(cw.apk_allows("<", "1.30.8", "1.30.7-r0"))
        self.assertFalse(cw.apk_allows("<", "1.30.8", "1.30.8-r0"))
        self.assertTrue(cw.apk_allows("<=", "1.30.8-r0", "1.30.8-r0"))
        self.assertTrue(cw.apk_allows(">=", "1.30", "1.30.8-r0"))
        self.assertTrue(cw.apk_allows(">", "1.9", "1.27"))

    def test_checksum_pin_allows_no_other_version(self):
        self.assertFalse(cw.apk_allows("><", "Q1abcdefghij=", "1.30.8-r0"))


class WorldPin(unittest.TestCase):
    world = cw.parse_world(NGINX_WORLD + "zlib~1.3\n")

    def test_pinned_outside_the_fixed_version(self):
        self.assertEqual(cw.world_pin(vuln(), self.world), "nginx=1.30.6-r1")

    def test_constraint_that_allows_a_fixed_version(self):
        self.assertIsNone(cw.world_pin(vuln(pkg="zlib", installed="1.3.1-r0", fixed="1.3.2-r0"), self.world))

    def test_one_allowed_fixed_version_is_enough(self):
        world = cw.parse_world("nginx<1.30.8\n")
        self.assertIsNone(cw.world_pin(vuln(fixed="1.30.7-r0, 1.30.8-r0"), world))
        self.assertEqual(cw.world_pin(vuln(fixed="1.30.8-r0, 1.31.1-r0"), world), "nginx<1.30.8")

    def test_only_os_packages(self):
        self.assertIsNone(cw.world_pin(vuln(cls="lang-pkgs", typ="node-pkg"), self.world))

    def test_package_not_in_world(self):
        self.assertIsNone(cw.world_pin(vuln(pkg="busybox", installed="1.37.0-r1", fixed="1.37.0-r2"), self.world))


class FinalBase(unittest.TestCase):
    def test_last_stage(self):
        self.assertEqual(cw.final_base(FRONT_DOCKERFILE), NGINX_BASE)

    def test_arg_default_before_from(self):
        dockerfile = "ARG VERSION=17.12\nFROM docker.io/library/postgres:${VERSION}-alpine3.24\nRUN apk upgrade\n"
        self.assertEqual(cw.final_base(dockerfile), "docker.io/library/postgres:17.12-alpine3.24")

    def test_stage_name_and_flags(self):
        dockerfile = textwrap.dedent("""\
            ARG BASE="docker.io/library/alpine:3.24"
            FROM --platform=$BUILDPLATFORM $BASE AS base
            FROM base AS runtime
            FROM runtime
            """)
        self.assertEqual(cw.final_base(dockerfile), "docker.io/library/alpine:3.24")


class PinnedInDockerfile(unittest.TestCase):
    def test_apk_add_with_a_version(self):
        dockerfile = "RUN set -eux; \\\n    apk add --no-cache \\\n        curl nginx=1.30.6-r1 tzdata\n"
        self.assertTrue(cw.pinned_in_dockerfile(dockerfile, "nginx"))
        self.assertFalse(cw.pinned_in_dockerfile(dockerfile, "curl"))

    def test_other_constraints_are_not_apk_pins(self):
        self.assertFalse(cw.pinned_in_dockerfile(FRONT_DOCKERFILE, "nginx"))
        dockerfile = "ARG NGINX=1.30\nRUN ./configure --with-lua=luajit\nRUN apk add --no-cache luajit-dev\n"
        self.assertFalse(cw.pinned_in_dockerfile(dockerfile, "lua"))
        self.assertFalse(cw.pinned_in_dockerfile(dockerfile, "luajit"))


class BaseUpdated(unittest.TestCase):
    def test_current_base_pins_a_fixed_version(self):
        self.assertEqual(cw.base_updated(vuln(), cw.parse_world(NGINX_WORLD_FIXED)), "nginx=1.30.8-r0")

    def test_current_base_allows_a_fixed_version(self):
        self.assertEqual(cw.base_updated(vuln(), cw.parse_world("nginx~1.30\n")), "nginx~1.30")
        self.assertEqual(cw.base_updated(vuln(fixed="1.30.8-r0, 1.31.1-r0"), cw.parse_world("nginx<1.31\n")), "nginx<1.31")

    def test_current_base_still_pins_a_vulnerable_version(self):
        self.assertIsNone(cw.base_updated(vuln(), cw.parse_world(NGINX_WORLD)))
        self.assertIsNone(cw.base_updated(vuln(), cw.parse_world("nginx=1.30.7-r0\n")))
        self.assertIsNone(cw.base_updated(vuln(), cw.parse_world("nginx><Q1abcdefghij=\n")))

    def test_current_base_no_longer_constrains_the_package(self):
        self.assertIsNone(cw.base_updated(vuln(), cw.parse_world("busybox\nnginx\n")))

    def test_unreadable_base(self):
        self.assertIsNone(cw.base_updated(vuln(), None))
        self.assertIsNone(cw.base_updated(vuln(), {}))


class CurrentBaseWorld(unittest.TestCase):
    def test_each_base_is_pulled_once(self):
        read = []

        def read_image_file(image, path, pull=False):
            read.append((image, path, pull))
            return {NGINX_BASE: NGINX_WORLD_FIXED}.get(image)

        cache = {}
        with mock.patch.object(cw, "read_image_file", read_image_file):
            for _ in range(3):
                self.assertEqual(cw.current_base_world(NGINX_BASE, cache), {"nginx": ("nginx=1.30.8-r0", "=", "1.30.8-r0")})
                # A base that cannot be read is not pulled again either.
                self.assertIsNone(cw.current_base_world("docker.io/example/gone:1", cache))
        self.assertEqual(read, [(NGINX_BASE, "/etc/apk/world", True), ("docker.io/example/gone:1", "/etc/apk/world", True)])


class FixOf(unittest.TestCase):
    image = "ghcr.io/unxwares/front:1.0"
    built = {image: "images/front"}
    world = cw.parse_world(NGINX_WORLD)

    def pinned(self, dockerfile=FRONT_DOCKERFILE, **kw):
        v = vuln(**kw)
        pin = cw.pin_of(v, self.world, dockerfile)
        if pin:
            v["Pin"] = pin
        return v

    def test_pinned_by_the_base(self):
        v = self.pinned()
        self.assertEqual(v["Pin"], ("nginx=1.30.6-r1", NGINX_BASE))
        self.assertFalse(cw.rebuild_brings(v))
        self.assertEqual(cw.fix_of(self.image, [v], {}, self.built),
                         f"bump the base (`{NGINX_BASE}` pins `nginx=1.30.6-r1`)")

    def test_pinned_by_our_dockerfile(self):
        v = self.pinned(dockerfile=FRONT_DOCKERFILE + "RUN apk add --no-cache nginx=1.30.6-r1\n")
        self.assertEqual(v["Pin"], ("nginx=1.30.6-r1", None))
        self.assertEqual(cw.fix_of(self.image, [v], {}, self.built), "pull request (`images/`)")

    def test_pinned_by_a_base_updated_since(self):
        v = self.pinned()
        v["BaseUpdated"] = cw.base_updated(v, cw.parse_world(NGINX_WORLD_FIXED))
        self.assertTrue(cw.rebuild_brings(v))
        self.assertEqual(cw.fix_of(self.image, [v], {}, self.built), "rebuild (base updated)")
        self.assertEqual(cw.fix_of("ghcr.io/unxwares/front:0.9", [v], {}, self.built),
                         "rebuild of a tag images.yaml no longer builds: update the chart")

    def test_base_updated_and_plain_rebuild(self):
        updated = self.pinned(vid="CVE-2026-0001", BaseUpdated="nginx=1.30.8-r0")
        plain = vuln(vid="CVE-2026-0002", fixed="1.30.6-r2")
        self.assertEqual(cw.fix_of(self.image, [updated, plain], {}, self.built), "rebuild")
        still = self.pinned(vid="CVE-2026-0003", fixed="1.30.9-r0")
        self.assertEqual(cw.fix_of(self.image, [updated, still], {}, self.built), "rebuild (base updated)")

    def test_os_package_not_pinned(self):
        v = self.pinned(pkg="busybox", installed="1.37.0-r1", fixed="1.37.0-r2")
        self.assertNotIn("Pin", v)
        self.assertEqual(cw.fix_of(self.image, [v], {}, self.built), "rebuild")

    def test_a_reachable_fixed_version_is_a_rebuild(self):
        world = cw.parse_world("nginx<1.30.8\n")
        vs = []
        for vid, fixed in (("CVE-2026-0001", "1.30.7-r0"), ("CVE-2026-0002", "1.30.8-r0")):
            v = vuln(vid=vid, fixed=fixed)
            pin = cw.pin_of(v, world, FRONT_DOCKERFILE)
            if pin:
                v["Pin"] = pin
            vs.append(v)
        self.assertEqual(cw.fix_of(self.image, vs, {}, self.built), "rebuild")

    def test_accepted_first(self):
        v = self.pinned()
        self.assertEqual(cw.fix_of(self.image, [v], {"ghcr.io/unxwares/front": {"CVE-2026-0001"}}, self.built),
                         "accepted (`.trivyignore`)")

    def test_application_dependency(self):
        v = vuln(pkg="glob", cls="lang-pkgs", typ="node-pkg", installed="13.0.7", fixed="14.0.2")
        self.assertEqual(cw.fix_of(self.image, [v], {}, self.built), "pull request (`images/`)")


class RebuildCandidates(unittest.TestCase):
    def test_pinned_packages_never_trigger_a_rebuild(self):
        front, back, old = "ghcr.io/unxwares/front:1.0", "ghcr.io/unxwares/back:2.0", "ghcr.io/unxwares/back:1.9"
        built = {front: "images/front", back: "images/back"}
        pinned = vuln(Pin=("nginx=1.30.6-r1", NGINX_BASE))
        unpinned = vuln(pkg="busybox", vid="CVE-2026-0002", installed="1.37.0-r1", fixed="1.37.0-r2")
        medium = vuln(pkg="zlib", vid="CVE-2026-0003", severity="MEDIUM", installed="1.3.1-r0", fixed="1.3.2-r0")
        accepted = vuln(pkg="musl", vid="CVE-2026-0004", installed="1.2.5-r9", fixed="1.2.5-r10")
        ours = [(front, pinned), (front, unpinned), (back, medium), (back, accepted), (old, unpinned)]
        self.assertEqual(cw.rebuild_candidates(ours, built, {"ghcr.io/unxwares/back": {"CVE-2026-0004"}}),
                         {front: [unpinned]})
        self.assertEqual(cw.rebuild_candidates([(front, pinned)], built, {}), {})

    def test_base_updated_triggers_a_rebuild(self):
        front, old = "ghcr.io/unxwares/front:1.0", "ghcr.io/unxwares/front:0.9"
        updated = vuln(Pin=("nginx=1.30.6-r1", NGINX_BASE), BaseUpdated="nginx=1.30.8-r0")
        medium = vuln(vid="CVE-2026-0005", severity="MEDIUM", Pin=("nginx=1.30.6-r1", NGINX_BASE),
                      BaseUpdated="nginx=1.30.8-r0")
        to_rebuild = cw.rebuild_candidates([(front, updated), (front, medium), (old, updated)], {front: "images/front"}, {})
        self.assertEqual(to_rebuild, {front: [updated]})
        self.assertEqual(cw.rebuild_candidates([(front, updated)], {front: "images/front"},
                                               {"ghcr.io/unxwares/front": {"CVE-2026-0001"}}), {})
        self.assertIn(f"| `{front}` | nginx (base updated) | 1.30.6-r1 | 1.30.8-r0 | CVE-2026-0001 (C) |",
                      cw.rebuild_table(to_rebuild))


def tar_of(name, text):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        data = text.encode()
        info = tarfile.TarInfo(name)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class ReadImageFile(unittest.TestCase):
    def fake_docker(self, create_ok=True, cp_ok=True):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            if cmd[1] == "create":
                if not create_ok:
                    raise subprocess.CalledProcessError(1, cmd, stderr="manifest unknown")
                return subprocess.CompletedProcess(cmd, 0, stdout="0123abcd\n")
            if cmd[1] == "cp":
                if not cp_ok:
                    raise subprocess.CalledProcessError(1, cmd, stderr=b"no such file")
                return subprocess.CompletedProcess(cmd, 0, stdout=tar_of("world", NGINX_WORLD))
            return subprocess.CompletedProcess(cmd, 0, stdout="")
        return calls, run

    def test_reads_the_file_without_running_the_image(self):
        calls, run = self.fake_docker()
        with mock.patch.object(cw.subprocess, "run", run):
            self.assertEqual(cw.read_image_file("ghcr.io/unxwares/front:1.0", "/etc/apk/world"), NGINX_WORLD)
        self.assertEqual([c[1] for c in calls], ["create", "cp", "rm"])
        self.assertEqual(calls[0][2:], ["ghcr.io/unxwares/front:1.0", "none"])
        self.assertEqual(calls[1][2:], ["0123abcd:/etc/apk/world", "-"])
        self.assertNotIn("start", [c[1] for c in calls])

    def test_pull_reads_the_current_build_of_the_tag(self):
        calls, run = self.fake_docker()
        with mock.patch.object(cw.subprocess, "run", run):
            self.assertEqual(cw.read_image_file(NGINX_BASE, "/etc/apk/world", pull=True), NGINX_WORLD)
        self.assertEqual([c[1] for c in calls], ["create", "cp", "rm"])
        self.assertEqual(calls[0][2:], ["--pull", "always", NGINX_BASE, "none"])
        self.assertNotIn("start", [c[1] for c in calls])

    def test_unreadable(self):
        for create_ok, cp_ok, steps in ((False, True, ["create"]), (True, False, ["create", "cp", "rm"])):
            calls, run = self.fake_docker(create_ok, cp_ok)
            with mock.patch.object(cw.subprocess, "run", run), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertIsNone(cw.read_image_file("ghcr.io/unxwares/front:1.0", "/etc/apk/world"))
            self.assertEqual([c[1] for c in calls], steps)
            self.assertIn("::warning::ghcr.io/unxwares/front:1.0: cannot read /etc/apk/world", out.getvalue())


def trivy_report(family, *vulns):
    return {"Metadata": {"OS": {"Family": family, "Name": "3.24.1"}, "ImageConfig": {"config": {"Labels": {}}}},
            "Results": [{"Target": "image", "Class": v["Class"], "Type": v["Type"],
                         "Vulnerabilities": [{k: x for k, x in v.items() if k not in ("Class", "Type")}]}
                        for v in vulns]}


class Main(unittest.TestCase):
    """The whole watch on a small repository: an image on the nginx-unprivileged base (nginx pinned), one on Alpine."""
    front, back = "ghcr.io/unxwares/front:1.0", "ghcr.io/unxwares/back:2.0"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        files = {
            "charts/app/Chart.yaml": textwrap.dedent(f"""\
                apiVersion: v2
                name: app
                version: 2026.11.1
                annotations:
                  artifacthub.io/images: |
                    - name: front
                      image: {self.front}
                    - name: back
                      image: {self.back}
                """),
            "images/front/Dockerfile": FRONT_DOCKERFILE,
            "images/back/Dockerfile": "FROM docker.io/library/alpine:3.24\nARG VERSION=2.0\nRUN apk upgrade --no-cache\n",
            "images/upstream.yaml": "images/front: docker.io/example/front:{tag}\n",
            ".github/workflows/images.yaml": textwrap.dedent("""\
                jobs:
                  build:
                    strategy:
                      matrix:
                        image:
                          - { name: front, context: images/front, suffix: "" }
                          - { name: back, context: images/back, suffix: "" }
                """),
        }
        for path, text in files.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text)

    def tearDown(self):
        self.tmp.cleanup()

    def run_watch(self, reports, worlds, blocked=""):
        read = []

        def read_image_file(image, path, pull=False):
            read.append((image, path, pull))
            return worlds.get(image)

        env = {k: v for k, v in os.environ.items() if k not in ("CHARTS", "GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID")}
        env["REBUILD_BLOCKED"] = blocked
        out = self.root / "out"
        with mock.patch.object(cw, "ROOT", self.root), mock.patch.object(cw, "scan", lambda image: reports.get(image)), \
                mock.patch.object(cw, "read_image_file", read_image_file), mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(io.StringIO()) as stdout:
            cw.main(["cve-watch.py", str(out)])
        result = {name: (out / name).read_text() for name in ("report.md", "rebuild.json", "rebuild.md", "state.json")}
        result["rebuild.json"] = json.loads(result["rebuild.json"])
        result["state.json"] = json.loads(result["state.json"])
        return result, read, stdout.getvalue()

    def reports(self):
        return {
            self.front: trivy_report("alpine", vuln(), vuln(vid="CVE-2026-0005", severity="MEDIUM")),
            self.back: trivy_report("alpine", vuln(pkg="busybox", vid="CVE-2026-0002", installed="1.37.0-r1",
                                                    fixed="1.37.0-r2", severity="HIGH")),
            # The official image of the comparison: never read, never an alert.
            "docker.io/example/front:1.0": trivy_report("alpine", vuln()),
        }

    def test_base_pin_is_reported_and_not_rebuilt(self):
        result, read, stdout = self.run_watch(self.reports(), {self.front: NGINX_WORLD, self.back: "busybox\n",
                                                               NGINX_BASE: NGINX_WORLD})
        report = result["report.md"]
        self.assertIn(f"| `{self.front}` | nginx | 1.30.6-r1 | 1.30.8-r0 | CVE-2026-0001 (C), CVE-2026-0005 (M) | "
                      f"bump the base (`{NGINX_BASE}` pins `nginx=1.30.6-r1`) |", report)
        self.assertIn(f"| `{self.back}` | busybox | 1.37.0-r1 | 1.37.0-r2 | CVE-2026-0002 (H) | rebuild |", report)
        self.assertIn("`bump the base` when the base image named pins the installed version", report)
        self.assertIn("`rebuild (base updated)` when the base image pins the installed version", report)
        self.assertEqual(result["rebuild.json"]["rebuild"], True)
        self.assertEqual([i["image"] for i in result["rebuild.json"]["images"]], [self.back])
        self.assertNotIn("nginx", result["rebuild.md"])
        # Still a fixable critical vulnerability for the comment on new ones.
        self.assertIn("ghcr.io/unxwares/front|nginx|CVE-2026-0001", result["state.json"])
        # The current build of the base, pulled: it still pins nginx=1.30.6-r1.
        self.assertEqual(sorted(read), [(NGINX_BASE, "/etc/apk/world", True), (self.back, "/etc/apk/world", False),
                                        (self.front, "/etc/apk/world", False)])
        self.assertIn("rebuild: requested for ghcr.io/unxwares/back:2.0", stdout)

    def test_only_a_base_pin_requests_nothing(self):
        reports = self.reports()
        reports[self.back] = trivy_report("alpine")
        result, read, stdout = self.run_watch(reports, {self.front: NGINX_WORLD, NGINX_BASE: NGINX_WORLD})
        self.assertIn("Nothing that a rebuild would fix.", result["report.md"])
        self.assertEqual(result["rebuild.json"], {"rebuild": False, "blocked": "", "images": []})
        self.assertEqual(result["rebuild.md"], "")
        self.assertEqual(read, [(self.front, "/etc/apk/world", False), (NGINX_BASE, "/etc/apk/world", True)])
        self.assertIn("rebuild: nothing to rebuild", stdout)

    def test_base_updated_requests_a_rebuild(self):
        result, read, stdout = self.run_watch(self.reports(), {self.front: NGINX_WORLD, self.back: "busybox\n",
                                                               NGINX_BASE: NGINX_WORLD_FIXED})
        self.assertIn(f"| `{self.front}` | nginx | 1.30.6-r1 | 1.30.8-r0 | CVE-2026-0001 (C), CVE-2026-0005 (M) | "
                      "rebuild (base updated) |", result["report.md"])
        rebuild = result["rebuild.json"]
        self.assertEqual(rebuild["rebuild"], True)
        self.assertEqual([i["image"] for i in rebuild["images"]], [self.back, self.front])
        # The critical one only, as for any rebuild.
        self.assertEqual([v["id"] for v in rebuild["images"][1]["vulnerabilities"]], ["CVE-2026-0001"])
        self.assertIn("**Rebuild requested**", result["report.md"])
        self.assertIn(f"| `{self.front}` | nginx (base updated) | 1.30.6-r1 | 1.30.8-r0 | CVE-2026-0001 (C) |",
                      result["rebuild.md"])
        self.assertIn("rebuild: requested for ghcr.io/unxwares/back:2.0, ghcr.io/unxwares/front:1.0", stdout)
        self.assertEqual(read.count((NGINX_BASE, "/etc/apk/world", True)), 1)

    def test_base_updated_follows_the_rebuild_rule(self):
        blocked = "an image workflow run on main started less than 20 hours ago or is still running (url)"
        for why in (blocked, "this watch follows an image workflow run, and never starts another one"):
            result, _, stdout = self.run_watch(self.reports(), {self.front: NGINX_WORLD, NGINX_BASE: NGINX_WORLD_FIXED},
                                               blocked=why)
            self.assertEqual(result["rebuild.json"]["rebuild"], False)
            self.assertEqual(result["rebuild.json"]["blocked"], why)
            self.assertEqual([i["image"] for i in result["rebuild.json"]["images"]], [self.back, self.front])
            self.assertIn(f"**Rebuild not requested**: {why}.", result["report.md"])
            self.assertEqual(result["rebuild.md"], "")
            self.assertIn(f"rebuild: not requested ({why})", stdout)

    def test_unreadable_base_keeps_bump_the_base(self):
        reports = self.reports()
        reports[self.back] = trivy_report("alpine")
        result, read, _ = self.run_watch(reports, {self.front: NGINX_WORLD})
        self.assertIn(f"| `{self.front}` | nginx | 1.30.6-r1 | 1.30.8-r0 | CVE-2026-0001 (C), CVE-2026-0005 (M) | "
                      f"bump the base (`{NGINX_BASE}` pins `nginx=1.30.6-r1`) |", result["report.md"])
        self.assertEqual(result["rebuild.json"], {"rebuild": False, "blocked": "", "images": []})
        self.assertEqual(result["rebuild.md"], "")
        self.assertIn((NGINX_BASE, "/etc/apk/world", True), read)

    def test_each_base_is_pulled_once_per_run(self):
        side = "ghcr.io/unxwares/side:3.0"
        (self.root / "images/side").mkdir()
        (self.root / "images/side/Dockerfile").write_text(FRONT_DOCKERFILE.replace("ARG VERSION=1.0", "ARG VERSION=3.0"))
        workflow = self.root / ".github/workflows/images.yaml"
        workflow.write_text(workflow.read_text() + '          - { name: side, context: images/side, suffix: "" }\n')
        chart = self.root / "charts/app/Chart.yaml"
        chart.write_text(chart.read_text() + f"    - name: side\n      image: {side}\n")
        world = NGINX_WORLD + "nginx-module-njs=1.30.6.0.9.4-r1\n"
        njs = vuln(pkg="nginx-module-njs", vid="CVE-2026-0006", installed="1.30.6.0.9.4-r1", fixed="1.30.8.0.9.4-r1")
        reports = self.reports()
        reports[self.front] = trivy_report("alpine", vuln(), njs)
        reports[side] = trivy_report("alpine", vuln(vid="CVE-2026-0007", severity="HIGH"))
        result, read, _ = self.run_watch(reports, {self.front: world, side: NGINX_WORLD, self.back: "busybox\n",
                                                   NGINX_BASE: NGINX_WORLD_FIXED})
        self.assertEqual(read.count((NGINX_BASE, "/etc/apk/world", True)), 1)
        # The current base no longer lists njs: nothing says a rebuild brings its fix, so it stays `bump the base`.
        self.assertIn(f"| `{self.front}` | nginx-module-njs | 1.30.6.0.9.4-r1 | 1.30.8.0.9.4-r1 | CVE-2026-0006 (C) | "
                      f"bump the base (`{NGINX_BASE}` pins `nginx-module-njs=1.30.6.0.9.4-r1`) |", result["report.md"])
        self.assertIn(f"| `{side}` | nginx | 1.30.6-r1 | 1.30.8-r0 | CVE-2026-0007 (H) | rebuild (base updated) |",
                      result["report.md"])
        self.assertEqual({i["image"]: [v["id"] for v in i["vulnerabilities"]] for i in result["rebuild.json"]["images"]},
                         {self.back: ["CVE-2026-0002"], self.front: ["CVE-2026-0001"], side: ["CVE-2026-0007"]})

    def test_unreadable_world_keeps_the_rebuild(self):
        result, read, _ = self.run_watch(self.reports(), {})
        self.assertIn(f"| `{self.front}` | nginx | 1.30.6-r1 | 1.30.8-r0 | CVE-2026-0001 (C), CVE-2026-0005 (M) | rebuild |",
                      result["report.md"])
        self.assertEqual([i["image"] for i in result["rebuild.json"]["images"]], [self.back, self.front])
        self.assertNotIn(NGINX_BASE, [r[0] for r in read])

    def test_world_read_only_for_alpine_images_with_a_fixable_os_package(self):
        reports = self.reports()
        reports[self.front] = trivy_report("debian", vuln(pkg="libc6", installed="2.41-12", fixed="2.41-13", typ="debian"))
        reports[self.back] = trivy_report("alpine", vuln(pkg="glob", cls="lang-pkgs", typ="node-pkg",
                                                         installed="13.0.7", fixed="14.0.2"))
        _, read, _ = self.run_watch(reports, {})
        self.assertEqual(read, [])


if __name__ == "__main__":
    unittest.main()
