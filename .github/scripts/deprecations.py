#!/usr/bin/env python3
"""Check the deprecation policy of the charts (CONTRIBUTING.md, "Deprecation policy").

A chart lists its deprecations in charts/<chart>/deprecations.yaml (no file: no deprecations):

    deprecations:
      - id: kebab-case-id
        what: "`old.value.path`: what it does"
        replacement: "`new.value.path`"   # or null when nothing replaces it
        deprecatedIn: "2026.11.3"          # the chart version that marks it deprecated
        deprecatedOn: "2026-11-30"         # the date that version is published
        removeNotBefore: "2026-12-30"      # deprecatedOn + 30 days, at least
        removedIn: null                    # the chart version that removes it, once removed
        values: [old.value.path]           # optional: the value paths it covers (default: the paths in backquotes
                                           # at the start of `what`, before the colon)

Checks of the working tree, always:
  - every deprecations.yaml is well formed: fields, kebab-case unique ids, ISO dates, chart versions,
    removeNotBefore at least 30 days after deprecatedOn, deprecatedIn in the month of deprecatedOn, removedIn after
    deprecatedIn and in a month that reaches removeNotBefore;
  - an entry marked removed (removedIn set) whose value is still in values.yaml fails, and so does removedIn set to
    the chart version of the working tree (the release being made) before removeNotBefore;
  - an entry past removeNotBefore and not removed yet is reported as due (warning);
  - the values.yaml comment of an active deprecation starts with the policy's sentence (warning).

With --base <revision> (the commit a pull request merges into, or the previous commit of main), the breaking-change
guard compares each chart with that revision. Every value key path of the base values.yaml that is missing from the
working tree must be covered by a deprecation of the chart whose removedIn is the new chart version, on or after its
removeNotBefore; otherwise the check fails and asks to keep the value and deprecate it. Key paths are the keys of the
nested maps that values.schema.json describes with properties: the content of lists and of free-form maps (empty
maps, `# @schema skipProperties:true` such as resources, probes, security contexts) does not count, while a key whose
value is an empty map, an empty list or null does. Without a schema, every map counts. Also compared: a new entry
must be deprecated in the new chart version (or record an earlier deprecation that the base values.yaml already
announces with a DEPRECATED comment), a published removeNotBefore cannot move earlier, a value whose kind
changes (map, list, scalar) is reported (warning), and so are deprecations and removals missing from the
artifacthub.io/changes annotation.

Output: GitHub workflow commands (::error::, ::warning::, ::notice::) and, when GITHUB_STEP_SUMMARY is set, the
list of the deprecations. Exit status: 1 when a check fails, 2 on a usage or git error.

usage: .github/scripts/deprecations.py [--base REV] [--today YYYY-MM-DD] [--root DIR]
"""
import argparse, calendar, dataclasses, datetime, json, os, pathlib, re, subprocess, sys
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
MIN_DAYS = 30
POLICY = "CONTRIBUTING.md, \"Deprecation policy\""
VERSION_RE = re.compile(r"^(\d{4})\.([1-9]|1[0-2])\.([1-9]\d*)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PATH_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z_][A-Za-z0-9_-]*)*$")
# The value paths in backquotes at the start of `what`, before the colon: "`a.b`: ...", "`a.b`, `a.c`: ...".
LEADING_PATHS_RE = re.compile(r"^\s*((?:`[^`]+`\s*(?:,|and)?\s*)+):")
REQUIRED = ("id", "what", "deprecatedIn", "deprecatedOn", "removeNotBefore")
OPTIONAL = ("replacement", "removedIn", "values")


# --- findings ------------------------------------------------------------------------------------------------------

@dataclasses.dataclass
class Finding:
    level: str  # error, warning, notice
    file: str
    message: str
    line: int | None = None

    def command(self):
        props = f"file={self.file}" + (f",line={self.line}" if self.line else "")
        message = self.message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        return f"::{self.level} {props}::{message}"


class Report:
    def __init__(self):
        self.findings = []

    def add(self, level, file, message, line=None):
        self.findings.append(Finding(level, file, message, line))

    def error(self, file, message, line=None):
        self.add("error", file, message, line)

    def warning(self, file, message, line=None):
        self.add("warning", file, message, line)

    def notice(self, file, message, line=None):
        self.add("notice", file, message, line)

    def of(self, level):
        return [f for f in self.findings if f.level == level]


# --- trees: the working tree and a git revision ----------------------------------------------------------------------

class WorkTree:
    def __init__(self, root):
        self.root = pathlib.Path(root)

    def read(self, path):
        p = self.root / path
        return p.read_text() if p.is_file() else None

    def charts(self):
        return sorted(p.parent.name for p in (self.root / "charts").glob("*/Chart.yaml"))


class GitTree:
    def __init__(self, root, rev):
        self.root, self.rev = str(root), rev
        listing = self._git("ls-tree", "-r", "--name-only", rev, "--", "charts")
        self.files = set(listing.splitlines())

    def _git(self, *args):
        return subprocess.run(["git", "-C", self.root, *args], check=True, capture_output=True, text=True).stdout

    def read(self, path):
        return self._git("show", f"{self.rev}:{path}") if path in self.files else None

    def charts(self):
        return sorted(p.split("/")[1] for p in self.files if re.fullmatch(r"charts/[^/]+/Chart\.yaml", p))


class MemoryTree:
    """Files given as a dict (unit tests)."""

    def __init__(self, files):
        self.files = dict(files)

    def read(self, path):
        return self.files.get(path)

    def charts(self):
        return sorted(p.split("/")[1] for p in self.files if re.fullmatch(r"charts/[^/]+/Chart\.yaml", p))


# --- parsing --------------------------------------------------------------------------------------------------------

def parse_version(text):
    m = VERSION_RE.match(str(text)) if text is not None else None
    return tuple(int(g) for g in m.groups()) if m else None


def parse_date(value):
    if isinstance(value, datetime.datetime):
        return None
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str) and DATE_RE.match(value):
        try:
            return datetime.date.fromisoformat(value)
        except ValueError:
            return None
    return None


def month_end(version):
    year, month = version[0], version[1]
    return datetime.date(year, month, calendar.monthrange(year, month)[1])


def leading_paths(what):
    m = LEADING_PATHS_RE.match(what or "")
    if not m:
        return []
    return [p for p in re.findall(r"`([^`]+)`", m.group(1)) if PATH_RE.match(p)]


@dataclasses.dataclass
class Entry:
    id: str
    what: str
    replacement: str | None
    deprecated_in: str
    deprecated_on: datetime.date
    remove_not_before: datetime.date
    removed_in: str | None
    paths: list
    line: int | None

    @property
    def path_tuples(self):
        return [tuple(p.split(".")) for p in self.paths]

    def covers(self, path):
        return any(path[:len(c)] == c for c in self.path_tuples)

    def to_json(self):
        return {"id": self.id, "what": self.what, "replacement": self.replacement, "deprecatedIn": self.deprecated_in,
                "deprecatedOn": self.deprecated_on.isoformat(), "removeNotBefore": self.remove_not_before.isoformat(),
                "removedIn": self.removed_in, "values": self.paths}


def entry_lines(text):
    """Line (1-based) of each item of the deprecations list, in order."""
    try:
        root = yaml.compose(text)
    except yaml.YAMLError:
        return []
    if not isinstance(root, yaml.MappingNode):
        return []
    for key, value in root.value:
        if key.value == "deprecations" and isinstance(value, yaml.SequenceNode):
            return [item.start_mark.line + 1 for item in value.value]
    return []


def parse_deprecations(text, file, report):
    """The valid entries of a deprecations.yaml; every problem is reported as an error."""
    if text is None:
        return []
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        report.error(file, f"not valid YAML: {e}")
        return []
    if data is None:
        return []
    if not isinstance(data, dict) or set(data) - {"deprecations"}:
        report.error(file, "expected a single top-level key, `deprecations`, holding a list (see " + POLICY + ")")
        return []
    items = data.get("deprecations") or []
    if not isinstance(items, list):
        report.error(file, "`deprecations` must be a list")
        return []
    lines = entry_lines(text)
    entries, ids = [], set()
    for index, item in enumerate(items):
        line = lines[index] if index < len(lines) else None
        where = f"deprecation #{index + 1}"
        if not isinstance(item, dict):
            report.error(file, f"{where}: expected a map with the fields {', '.join(REQUIRED)}", line)
            continue
        if isinstance(item.get("id"), str):
            where = f"deprecation {item['id']}"
        problems = []
        missing = [k for k in REQUIRED if k not in item]
        if missing:
            problems.append("missing " + ", ".join(missing))
        unknown = sorted(str(k) for k in item if k not in REQUIRED + OPTIONAL)
        if unknown:
            problems.append("unknown field " + ", ".join(unknown) + f" (fields: {', '.join(REQUIRED + OPTIONAL)})")
        ident = item.get("id")
        if "id" in item:
            if not isinstance(ident, str) or not ID_RE.match(ident):
                problems.append(f"id {ident!r} is not kebab-case")
            elif ident in ids:
                problems.append(f"id {ident} is used twice")
        what = item.get("what")
        if "what" in item and (not isinstance(what, str) or not what.strip()):
            problems.append("`what` must be a non-empty string")
        replacement = item.get("replacement")
        if replacement is not None and (not isinstance(replacement, str) or not replacement.strip()):
            problems.append("`replacement` must be a non-empty string or null")
        deprecated_in = item.get("deprecatedIn")
        dep_version = parse_version(deprecated_in)
        if "deprecatedIn" in item and (not isinstance(deprecated_in, str) or dep_version is None):
            problems.append(f"deprecatedIn {deprecated_in!r} is not a chart version (year.month.number)")
        removed_in = item.get("removedIn")
        rem_version = parse_version(removed_in) if removed_in is not None else None
        if removed_in is not None and (not isinstance(removed_in, str) or rem_version is None):
            problems.append(f"removedIn {removed_in!r} is not a chart version (year.month.number) or null")
        dates = {}
        for key in ("deprecatedOn", "removeNotBefore"):
            if key in item:
                dates[key] = parse_date(item[key])
                if dates[key] is None:
                    problems.append(f"{key} {item[key]!r} is not an ISO date (YYYY-MM-DD)")
        paths = item.get("values")
        if paths is None:
            paths = leading_paths(what if isinstance(what, str) else "")
        elif not isinstance(paths, list) or not all(isinstance(p, str) and PATH_RE.match(p) for p in paths):
            problems.append("`values` must be a list of value paths such as `image.tag`")
            paths = []
        on, not_before = dates.get("deprecatedOn"), dates.get("removeNotBefore")
        if on and not_before and not_before < on + datetime.timedelta(days=MIN_DAYS):
            problems.append(f"removeNotBefore {not_before} is less than {MIN_DAYS} days after deprecatedOn {on} "
                            f"(at least {on + datetime.timedelta(days=MIN_DAYS)})")
        if on and dep_version and (dep_version[0], dep_version[1]) != (on.year, on.month):
            problems.append(f"deprecatedIn {deprecated_in} is not a version of the month of deprecatedOn {on}: the "
                            "version is the one published that day (calendar versioning)")
        if dep_version and rem_version and rem_version <= dep_version:
            problems.append(f"removedIn {removed_in} is not after deprecatedIn {deprecated_in}")
        if rem_version and not_before and month_end(rem_version) < not_before:
            problems.append(f"removedIn {removed_in} is published before removeNotBefore {not_before}")
        if problems:
            for p in problems:
                report.error(file, f"{where}: {p}", line)
            continue
        ids.add(ident)
        entries.append(Entry(ident, what, replacement, deprecated_in, on, not_before, removed_in, list(paths), line))
    return entries


def parse_changes(chart_meta):
    ann = (chart_meta or {}).get("annotations") or {}
    raw = ann.get("artifacthub.io/changes")
    try:
        changes = yaml.safe_load(raw) if isinstance(raw, str) else raw
    except yaml.YAMLError:
        return []
    return [c for c in (changes or []) if isinstance(c, dict)] if isinstance(changes, list) else []


@dataclasses.dataclass
class Chart:
    name: str
    version: str | None
    values: dict
    values_text: str
    schema: dict | None
    deprecations: list
    changes: list

    @property
    def dir(self):
        return f"charts/{self.name}"


def load_chart(tree, name, report, check=True):
    """Read a chart from a tree. Problems of the files are reported only when `check` (the working tree)."""
    sink = report if check else Report()
    base = f"charts/{name}"
    meta = {}
    try:
        meta = yaml.safe_load(tree.read(f"{base}/Chart.yaml") or "") or {}
    except yaml.YAMLError as e:
        sink.error(f"{base}/Chart.yaml", f"not valid YAML: {e}")
    values_text = tree.read(f"{base}/values.yaml") or ""
    values = {}
    try:
        values = yaml.safe_load(values_text) or {}
    except yaml.YAMLError as e:
        sink.error(f"{base}/values.yaml", f"not valid YAML: {e}")
    if not isinstance(values, dict):
        sink.error(f"{base}/values.yaml", "the values must be a map")
        values = {}
    schema = None
    schema_text = tree.read(f"{base}/values.schema.json")
    if schema_text:
        try:
            schema = json.loads(schema_text)
        except ValueError:
            schema = None
    deprecations = parse_deprecations(tree.read(f"{base}/deprecations.yaml"), f"{base}/deprecations.yaml", sink)
    version = str(meta.get("version")) if isinstance(meta, dict) and meta.get("version") is not None else None
    changes = parse_changes(meta if isinstance(meta, dict) else {})
    return Chart(name, version, values, values_text, schema, deprecations, changes)


# --- value key paths ------------------------------------------------------------------------------------------------

def kind(value):
    if value is None:
        return None
    if isinstance(value, dict):
        return "map"
    if isinstance(value, list):
        return "list"
    return "scalar"


def structured_paths(values, schema):
    """Key path -> value, for the keys of the maps that the schema describes with properties.

    A free-form map (no properties in the schema: an empty map, or `# @schema skipProperties:true`) and a list are
    leaves: their content is not part of the chart's interface. Without a schema, every map is walked."""
    paths = {}

    def walk(node, node_schema, prefix):
        for key, value in node.items():
            path = prefix + (str(key),)
            paths[path] = value
            if not isinstance(value, dict) or not value:
                continue
            child_schema = None
            if node_schema is not None:
                child_schema = (node_schema.get("properties") or {}).get(str(key))
                if not isinstance(child_schema, dict) or not child_schema.get("properties"):
                    continue
            walk(value, child_schema, path)

    walk(values or {}, schema, ())
    return paths


def all_paths(values):
    """Key path -> value, through every map."""
    paths = {}

    def walk(node, prefix):
        for key, value in node.items():
            path = prefix + (str(key),)
            paths[path] = value
            if isinstance(value, dict):
                walk(value, path)

    walk(values or {}, ())
    return paths


def key_lines(text):
    """Key path (as written) -> line index (0-based) of the key in a YAML file."""
    lines = {}
    try:
        root = yaml.compose(text)
    except yaml.YAMLError:
        return lines

    def walk(node, prefix):
        if not isinstance(node, yaml.MappingNode):
            return
        for key, value in node.value:
            if isinstance(key, yaml.ScalarNode):
                path = prefix + (key.value,)
                lines.setdefault(path, key.start_mark.line)
                walk(value, path)

    walk(root, ())
    return lines


def comment_above(text, index):
    """The comment lines directly above a line."""
    lines = text.splitlines()
    block = []
    i = index - 1
    while i >= 0 and lines[i].strip().startswith("#"):
        block.insert(0, lines[i].strip())
        i -= 1
    return block


def dotted(path):
    return ".".join(path)


# --- checks ---------------------------------------------------------------------------------------------------------

def check_entries(chart, today, report):
    """Checks of a chart's deprecations against its own values.yaml (working tree)."""
    file = f"{chart.dir}/deprecations.yaml"
    head_paths = all_paths(chart.values)
    lines = key_lines(chart.values_text)
    version = parse_version(chart.version)
    for e in chart.deprecations:
        present = [p for p in e.path_tuples if p in head_paths]
        if e.removed_in:
            for p in present:
                report.error(file, f"deprecation {e.id}: `{dotted(p)}` is marked removed in {e.removed_in} but is "
                                   f"still in {chart.dir}/values.yaml: remove the value, or set removedIn back to null",
                             e.line)
            if parse_version(e.removed_in) == version and today < e.remove_not_before:
                report.error(file, f"deprecation {e.id}: removed in {e.removed_in}, the version being released, "
                                   f"before its removeNotBefore {e.remove_not_before}: keep it until then ({POLICY})",
                             e.line)
            continue
        if today >= e.remove_not_before:
            report.warning(file, f"deprecation {e.id} ({e.what}) is due for removal since {e.remove_not_before}: "
                                 "remove it in the next release of the chart and set removedIn", e.line)
        expected = (f"DEPRECATED since {e.deprecated_in} ({e.deprecated_on.isoformat()}), "
                    f"removed not before {e.remove_not_before.isoformat()}")
        for p in present:
            if p not in lines:
                continue
            if not any(expected in c for c in comment_above(chart.values_text, lines[p])):
                report.warning(f"{chart.dir}/values.yaml",
                               f"`{dotted(p)}` is deprecated ({e.id}): start its `# --` comment with "
                               f"\"{expected}: use ...\"", lines[p] + 1)


def has_change(chart, kind_name):
    return any(str(c.get("kind", "")).lower() == kind_name for c in chart.changes)


def check_against_base(base, head, today, report):
    """The breaking-change guard and the checks that need the previous state of the chart."""
    file = f"{head.dir}/values.yaml"
    deps_file = f"{head.dir}/deprecations.yaml"
    head_version = parse_version(head.version)
    bumped = head.version != base.version
    base_entries = {e.id: e for e in base.deprecations}

    # New entries are deprecated by this release, or record a deprecation that an earlier release already announced
    # in values.yaml; published dates never move earlier.
    base_version = parse_version(base.version)
    base_lines = key_lines(base.values_text)
    for e in head.deprecations:
        old = base_entries.get(e.id)
        if old is None:
            dep_version = parse_version(e.deprecated_in)
            if dep_version == head_version:
                if e.deprecated_on < today:
                    report.warning(deps_file, f"deprecation {e.id}: deprecatedOn {e.deprecated_on} is before today "
                                              f"({today}): set it to the publication date of {e.deprecated_in}, and "
                                              "removeNotBefore 30 days later", e.line)
                if not has_change(head, "deprecated"):
                    report.warning(f"{head.dir}/Chart.yaml", f"deprecation {e.id} is new: add a `kind: deprecated` "
                                                             "entry to the artifacthub.io/changes annotation")
            elif base_version and dep_version <= base_version and any(
                    "DEPRECATED" in c
                    for p in e.path_tuples if p in base_lines
                    for c in comment_above(base.values_text, base_lines[p])):
                pass  # an earlier deprecation, announced in the published values.yaml, recorded now
            elif base_version and dep_version <= base_version and not e.paths:
                report.warning(deps_file, f"deprecation {e.id} records a deprecation of {e.deprecated_in}: check that "
                                          "this version announced it (no value path to verify)", e.line)
            else:
                report.error(deps_file, f"deprecation {e.id} is new: deprecatedIn must be the version of this release "
                                        f"({head.version}), not {e.deprecated_in}. An earlier version is accepted "
                                        "only when the published values.yaml already marks the value DEPRECATED",
                             e.line)
        elif e.remove_not_before < old.remove_not_before:
            report.error(deps_file, f"deprecation {e.id}: removeNotBefore moved from {old.remove_not_before} to "
                                    f"{e.remove_not_before}: a published date can only move later", e.line)
        if (e.removed_in and parse_version(e.removed_in) == head_version and (old is None or not old.removed_in)
                and not has_change(head, "removed")):
            report.warning(f"{head.dir}/Chart.yaml", f"deprecation {e.id} is removed in this release: add a "
                                                     "`kind: removed` entry to the artifacthub.io/changes annotation")

    # Every value key path of the base must still be there, or be removed through a due deprecation.
    base_paths = structured_paths(base.values, base.schema)
    head_paths = all_paths(head.values)
    uncovered = {}
    for path in base_paths:
        if path in head_paths:
            continue
        covering = [e for e in head.deprecations if e.covers(path)]
        allowed = [e for e in covering if e.removed_in and parse_version(e.removed_in) == head_version and bumped
                   and today >= e.remove_not_before]
        if not allowed:
            uncovered[path] = covering
    for path, covering in sorted(uncovered.items()):
        if path[:-1] in uncovered:
            continue  # reported with its parent
        name = dotted(path)
        if not covering:
            reason = ("was removed without a deprecation. Keep the value working (translate it to its replacement "
                      "in the templates), mark it deprecated and remove it in a release published at least "
                      f"{MIN_DAYS} days later ({POLICY})")
        else:
            e = covering[0]
            if not e.removed_in:
                reason = (f"is deprecated ({e.id}) but removedIn is null: set removedIn to {head.version} in the "
                          "release that removes it")
            elif not bumped:
                reason = f"is removed but the chart version is still {head.version}: bump it"
            elif parse_version(e.removed_in) != head_version:
                reason = (f"is removed in {head.version} but its deprecation ({e.id}) says removedIn: "
                          f"{e.removed_in}")
            else:
                reason = (f"cannot be removed before {e.remove_not_before} (deprecation {e.id}, deprecated in "
                          f"{e.deprecated_in} on {e.deprecated_on}): keep it until then")
        report.error(file, f"`{name}` {reason}")

    # A value that changes kind (map, list, scalar) breaks the values files that set it the old way.
    for path, old in base_paths.items():
        if path not in head_paths:
            continue
        before, after = kind(old), kind(head_paths[path])
        if before and after and before != after:
            report.warning(file, f"`{dotted(path)}` changes from a {before} to a {after}: values files that set it "
                                 "the old way may break; keep the old form working and deprecate it")


def run(head_tree, base_tree=None, today=None):
    report = Report()
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    charts = {}
    for name in head_tree.charts():
        chart = load_chart(head_tree, name, report)
        charts[name] = chart
        check_entries(chart, today, report)
    if base_tree is not None:
        for name in base_tree.charts():
            if name not in charts:
                report.notice(f"charts/{name}", f"chart {name} is gone: its published versions stay in the "
                                                "repository index, check that its users were told")
                continue
            base = load_chart(base_tree, name, report, check=False)
            check_against_base(base, charts[name], today, report)
    return report, charts


# --- output ---------------------------------------------------------------------------------------------------------

def summary(charts, report, today):
    rows = []
    for name, chart in sorted(charts.items()):
        for e in chart.deprecations:
            if e.removed_in:
                status = f"removed in {e.removed_in}"
            elif today >= e.remove_not_before:
                status = "due for removal"
            else:
                status = "active"
            rows.append(f"| {name} | {e.what} | {e.replacement or 'none'} | {e.deprecated_in} ({e.deprecated_on}) "
                        f"| {e.remove_not_before} | {status} |")
    out = ["### Deprecations", ""]
    if rows:
        out += ["| Chart | Deprecated | Replacement | Since | Removal not before | Status |",
                "|-------|------------|-------------|-------|--------------------|--------|", *rows]
    else:
        out.append("No chart has deprecations.")
    errors, warnings = report.of("error"), report.of("warning")
    out += ["", f"{len(errors)} error(s), {len(warnings)} warning(s): see {POLICY}."]
    for f in errors + warnings:
        out.append(f"- **{f.level}** `{f.file}`: {f.message}")
    return "\n".join(out) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--base", help="git revision to compare with (breaking-change guard)")
    parser.add_argument("--today", help="date of the check, YYYY-MM-DD (default: today, UTC)")
    parser.add_argument("--root", default=str(ROOT), help="repository root (default: this repository)")
    args = parser.parse_args(argv)
    today = None
    if args.today:
        today = parse_date(args.today)
        if today is None:
            parser.error(f"--today {args.today!r} is not a date (YYYY-MM-DD)")
    base_tree = None
    if args.base:
        try:
            base_tree = GitTree(args.root, args.base)
        except subprocess.CalledProcessError as e:
            print(f"::error::cannot read {args.base}: {e.stderr.strip()}")
            return 2
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    report, charts = run(WorkTree(args.root), base_tree, today)
    for f in report.findings:
        print(f.command())
    text = summary(charts, report, today)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            out.write(text)
    return 1 if report.of("error") else 0


if __name__ == "__main__":
    sys.exit(main())
