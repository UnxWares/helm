"""Unit tests of .github/scripts/deprecations.py.

usage: python3 -m unittest discover -s .github/scripts/tests -v
"""
import contextlib, datetime, io, json, pathlib, subprocess, sys, textwrap, unittest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parents[1]
sys.path.insert(0, str(SCRIPTS))

import deprecations as d  # noqa: E402

TODAY = datetime.date(2027, 1, 15)

VALUES = textwrap.dedent("""\
    image:
      # -- Image repository.
      repository: example/app
      tag: ""
    legacy:
      # -- Old switch.
      enabled: false
      mode: fast
    emptyMap: {}
    emptyList: []
    nothing: null
    extraEnv: []
    podAnnotations: {}
    resources:
      limits:
        cpu: 500m
    """)

# What helm-values-schema-json writes: properties for the structured maps, none for the free-form ones.
SCHEMA = {
    "type": "object",
    "properties": {
        "image": {"type": "object", "properties": {"repository": {"type": "string"}, "tag": {"type": "string"}}},
        "legacy": {"type": "object", "properties": {"enabled": {"type": "boolean"}, "mode": {"type": "string"}}},
        "emptyMap": {"type": "object"},
        "emptyList": {"type": "array"},
        "nothing": {"type": "null"},
        "extraEnv": {"type": "array"},
        "podAnnotations": {"type": "object"},
        "resources": {"type": "object"},
    },
}


def chart_yaml(version, changes=None):
    text = f"apiVersion: v2\nname: app\nversion: {version}\n"
    if changes:
        text += "annotations:\n  artifacthub.io/changes: |\n"
        text += "".join(f"    - kind: {k}\n      description: {k} something\n" for k in changes)
    return text


def entry(**fields):
    e = {"id": "legacy-enabled", "what": "`legacy.enabled`: the old switch", "replacement": "`image.tag`",
         "deprecatedIn": "2026.11.2", "deprecatedOn": "2026-11-30", "removeNotBefore": "2026-12-30",
         "removedIn": None}
    e.update(fields)
    return {k: v for k, v in e.items() if v is not ...}


def deprecations_yaml(*entries):
    return "# Deprecations of this chart.\n" + d.yaml.safe_dump({"deprecations": list(entries)}, sort_keys=False)


def tree(version="2026.11.2", values=VALUES, schema=SCHEMA, deps=None, changes=None):
    files = {"charts/app/Chart.yaml": chart_yaml(version, changes), "charts/app/values.yaml": values}
    if schema is not None:
        files["charts/app/values.schema.json"] = json.dumps(schema)
    if deps is not None:
        files["charts/app/deprecations.yaml"] = deps
    return d.MemoryTree(files)


def drop(text, *lines):
    """values text without the given lines (exact match)."""
    return "".join(l for l in text.splitlines(keepends=True) if l.rstrip("\n") not in lines)


def messages(report, level="error"):
    return [f.message for f in report.of(level)]


class ParseDeprecations(unittest.TestCase):
    def parse(self, text):
        report = d.Report()
        return d.parse_deprecations(text, "charts/app/deprecations.yaml", report), report

    def test_missing_file_means_no_deprecations(self):
        entries, report = self.parse(None)
        self.assertEqual(entries, [])
        self.assertEqual(report.findings, [])

    def test_empty_list(self):
        for text in ("deprecations: []\n", "# nothing yet\n", "deprecations:\n"):
            entries, report = self.parse(text)
            self.assertEqual((entries, report.findings), ([], []), text)

    def test_valid_entry(self):
        entries, report = self.parse(deprecations_yaml(entry()))
        self.assertEqual(report.findings, [])
        e = entries[0]
        self.assertEqual((e.id, e.deprecated_in, e.removed_in), ("legacy-enabled", "2026.11.2", None))
        self.assertEqual((e.deprecated_on, e.remove_not_before), (datetime.date(2026, 11, 30), datetime.date(2026, 12, 30)))
        self.assertEqual(e.paths, ["legacy.enabled"])
        self.assertEqual(e.line, 3)

    def test_unquoted_dates_and_optional_fields(self):
        text = textwrap.dedent("""\
            deprecations:
              - id: old-mode
                what: "`legacy.mode`: the mode"
                deprecatedIn: "2026.11.2"
                deprecatedOn: 2026-11-30
                removeNotBefore: 2027-01-05
            """)
        entries, report = self.parse(text)
        self.assertEqual(report.findings, [])
        self.assertEqual((entries[0].replacement, entries[0].removed_in), (None, None))

    def test_leading_paths(self):
        cases = {
            "`a.b`: what it does": ["a.b"],
            "`a.b`, `a.c`: both": ["a.b", "a.c"],
            "`a.b` and `c`: both": ["a.b", "c"],
            "`imageProvider: official`: the official image": [],
            "The `a.b` value: no leading path": [],
            "`a.b` without a colon": [],
        }
        for what, paths in cases.items():
            self.assertEqual(d.leading_paths(what), paths, what)

    def test_values_field_overrides_what(self):
        entries, report = self.parse(deprecations_yaml(entry(what="The legacy block", values=["legacy"])))
        self.assertEqual(report.findings, [])
        self.assertEqual(entries[0].paths, ["legacy"])

    def test_invalid_entries(self):
        cases = [
            (entry(id="Legacy_Enabled"), "not kebab-case"),
            (entry(what=""), "`what` must be a non-empty string"),
            (entry(replacement=""), "`replacement` must be a non-empty string or null"),
            (entry(deprecatedIn="2026.13.1"), "is not a chart version"),
            (entry(deprecatedIn="v2026.11.2"), "is not a chart version"),
            (entry(removedIn="soon"), "removedIn 'soon' is not a chart version"),
            (entry(deprecatedOn="30/11/2026"), "deprecatedOn '30/11/2026' is not an ISO date"),
            (entry(removeNotBefore="2026-02-30"), "is not an ISO date"),
            (entry(removeNotBefore="2026-12-29"), "less than 30 days after deprecatedOn"),
            (entry(deprecatedIn="2026.12.1"), "is not a version of the month of deprecatedOn"),
            (entry(removedIn="2026.11.2"), "is not after deprecatedIn"),
            (entry(removedIn="2026.12.5", removeNotBefore="2027-01-02"), "is published before removeNotBefore"),
            (entry(values="legacy.enabled"), "`values` must be a list of value paths"),
            (entry(extra="x"), "unknown field extra"),
            (entry(removeNotBefore=...), "missing removeNotBefore"),
        ]
        for item, expected in cases:
            entries, report = self.parse(deprecations_yaml(item))
            self.assertEqual(entries, [], item)
            self.assertTrue(any(expected in m for m in messages(report)), (item, messages(report)))
            self.assertEqual(report.findings[0].line, 3, item)

    def test_exactly_thirty_days_and_month_end(self):
        entries, report = self.parse(deprecations_yaml(entry(removedIn="2026.12.3")))
        self.assertEqual(report.findings, [])  # removed in December, removeNotBefore December 30
        self.assertEqual(entries[0].removed_in, "2026.12.3")

    def test_duplicate_id(self):
        entries, report = self.parse(deprecations_yaml(entry(), entry()))
        self.assertEqual(len(entries), 1)
        self.assertIn("used twice", messages(report)[0])
        self.assertEqual(report.findings[0].line, 10)

    def test_malformed_file(self):
        for text, expected in (("deprecations: {a: 1}\n", "must be a list"),
                               ("- id: x\n", "single top-level key"),
                               ("deprecations: [\n", "not valid YAML"),
                               ("deprecations: []\nother: 1\n", "single top-level key"),
                               ("deprecations:\n  - just a string\n", "expected a map")):
            entries, report = self.parse(text)
            self.assertEqual(entries, [], text)
            self.assertTrue(any(expected in m for m in messages(report)), (text, messages(report)))


class KeyPaths(unittest.TestCase):
    def test_structured_paths_skip_free_form_content(self):
        paths = d.structured_paths(d.yaml.safe_load(VALUES), SCHEMA)
        self.assertIn(("resources",), paths)
        self.assertNotIn(("resources", "limits"), paths)
        self.assertIn(("legacy", "enabled"), paths)
        for key in ("emptyMap", "emptyList", "nothing", "extraEnv", "podAnnotations"):
            self.assertIn((key,), paths)

    def test_lists_are_leaves(self):
        paths = d.structured_paths({"hosts": [{"host": "a", "paths": ["/"]}]}, None)
        self.assertEqual(list(paths), [("hosts",)])

    def test_without_schema_every_map_counts(self):
        paths = d.structured_paths(d.yaml.safe_load(VALUES), None)
        self.assertIn(("resources", "limits", "cpu"), paths)

    def test_key_lines_and_comment(self):
        lines = d.key_lines(VALUES)
        self.assertEqual(lines[("legacy", "enabled")], 6)
        self.assertEqual(d.comment_above(VALUES, lines[("legacy", "enabled")]), ["# -- Old switch."])
        self.assertEqual(d.comment_above(VALUES, lines[("legacy",)]), [])


class Guard(unittest.TestCase):
    """The breaking-change guard: base = the main commit, head = the pull request."""

    def check(self, head, base=None, today=TODAY):
        report, _ = d.run(head, base if base is not None else tree(), today)
        return report

    def test_nothing_changed(self):
        report = self.check(tree())
        self.assertEqual(report.findings, [])

    def test_added_value_is_fine(self):
        report = self.check(tree("2026.11.3", values=VALUES + "newValue: 1\n"))
        self.assertEqual(report.findings, [])

    def test_removed_value_without_deprecation_fails(self):
        report = self.check(tree("2026.11.3", values=drop(VALUES, "  mode: fast")))
        self.assertEqual(len(report.of("error")), 1)
        message = messages(report)[0]
        self.assertIn("`legacy.mode` was removed without a deprecation", message)
        self.assertIn("Keep the value working", message)
        self.assertEqual(report.of("error")[0].file, "charts/app/values.yaml")

    def test_empty_map_list_and_null_values_count(self):
        for line in ("emptyMap: {}", "emptyList: []", "nothing: null", "extraEnv: []", "podAnnotations: {}"):
            report = self.check(tree("2026.11.3", values=drop(VALUES, line)))
            self.assertEqual(len(report.of("error")), 1, line)
            self.assertIn(f"`{line.split(':')[0]}` was removed without a deprecation", messages(report)[0])

    def test_free_form_content_does_not_count(self):
        values = VALUES.replace("resources:\n  limits:\n    cpu: 500m\n", "resources: {}\n")
        values = values.replace("extraEnv: []", "extraEnv:\n  - name: A\n    value: b")
        values = values.replace("podAnnotations: {}", "podAnnotations:\n  example.com/a: b")
        report = self.check(tree("2026.11.3", values=values))
        self.assertEqual(report.findings, [])
        # ... and the other way round: content of the base's free-form maps and lists may go away.
        report = self.check(tree("2026.11.4"), base=tree("2026.11.3", values=values))
        self.assertEqual(report.findings, [])

    def test_removed_map_reported_once(self):
        values = drop(VALUES, "legacy:", "  # -- Old switch.", "  enabled: false", "  mode: fast")
        report = self.check(tree("2026.11.3", values=values))
        self.assertEqual(len(report.of("error")), 1)
        self.assertIn("`legacy` was removed", messages(report)[0])

    def test_emptied_structured_map(self):
        values = VALUES.replace("legacy:\n  # -- Old switch.\n  enabled: false\n  mode: fast\n", "legacy: {}\n")
        report = self.check(tree("2026.11.3", values=values))
        self.assertEqual(sorted(m.split("`")[1] for m in messages(report)), ["legacy.enabled", "legacy.mode"])

    def test_due_deprecation_allows_removal(self):
        base = tree("2026.12.4", deps=deprecations_yaml(entry()))
        head = tree("2027.1.1", values=drop(VALUES, "  enabled: false"),
                    deps=deprecations_yaml(entry(removedIn="2027.1.1")), changes=["removed"])
        report = self.check(head, base, today=datetime.date(2027, 1, 2))
        self.assertEqual(report.findings, [])

    def test_removal_on_the_first_allowed_day(self):
        base = tree("2026.12.4", deps=deprecations_yaml(entry()))
        head = tree("2026.12.5", values=drop(VALUES, "  enabled: false"),
                    deps=deprecations_yaml(entry(removedIn="2026.12.5")), changes=["removed"])
        self.assertEqual(self.check(head, base, today=datetime.date(2026, 12, 30)).findings, [])

    def test_removal_before_remove_not_before_fails(self):
        base = tree("2026.12.4", deps=deprecations_yaml(entry()))
        head = tree("2026.12.5", values=drop(VALUES, "  enabled: false"),
                    deps=deprecations_yaml(entry(removedIn="2026.12.5")), changes=["removed"])
        report = self.check(head, base, today=datetime.date(2026, 12, 29))
        self.assertTrue(any("cannot be removed before 2026-12-30" in m for m in messages(report)), messages(report))
        self.assertTrue(any("before its removeNotBefore 2026-12-30" in m for m in messages(report)), messages(report))

    def test_deprecated_but_removed_in_not_set_fails(self):
        base = tree("2026.12.4", deps=deprecations_yaml(entry()))
        head = tree("2027.1.1", values=drop(VALUES, "  enabled: false"), deps=deprecations_yaml(entry()))
        report = self.check(head, base)
        self.assertEqual(len(report.of("error")), 1)
        self.assertIn("removedIn is null: set removedIn to 2027.1.1", messages(report)[0])

    def test_removed_in_another_version_fails(self):
        base = tree("2026.12.4", deps=deprecations_yaml(entry()))
        head = tree("2027.1.2", values=drop(VALUES, "  enabled: false"),
                    deps=deprecations_yaml(entry(removedIn="2027.1.1")))
        self.assertIn("says removedIn: 2027.1.1", messages(self.check(head, base))[0])

    def test_removal_without_version_bump_fails(self):
        base = tree("2027.1.1", deps=deprecations_yaml(entry()))
        head = tree("2027.1.1", values=drop(VALUES, "  enabled: false"),
                    deps=deprecations_yaml(entry(removedIn="2027.1.1")), changes=["removed"])
        self.assertIn("chart version is still 2027.1.1: bump it", messages(self.check(head, base))[0])

    def test_deprecation_of_a_parent_covers_its_keys(self):
        legacy = entry(id="legacy", what="The legacy block", values=["legacy"])
        base = tree("2026.12.4", deps=deprecations_yaml(legacy))
        values = drop(VALUES, "legacy:", "  # -- Old switch.", "  enabled: false", "  mode: fast")
        head = tree("2027.1.1", values=values, deps=deprecations_yaml(dict(legacy, removedIn="2027.1.1")),
                    changes=["removed"])
        self.assertEqual(self.check(head, base).findings, [])

    def test_deprecation_of_a_child_does_not_cover_its_siblings(self):
        base = tree("2026.12.4", deps=deprecations_yaml(entry()))
        values = drop(VALUES, "legacy:", "  # -- Old switch.", "  enabled: false", "  mode: fast")
        head = tree("2027.1.1", values=values, deps=deprecations_yaml(entry(removedIn="2027.1.1")),
                    changes=["removed"])
        # `legacy` itself goes away: reported once, for the map
        self.assertEqual([m.split("`")[1] for m in messages(self.check(head, base))], ["legacy"])

    def test_marked_removed_but_still_in_values_fails(self):
        base = tree("2026.12.4", deps=deprecations_yaml(entry()))
        head = tree("2027.1.1", deps=deprecations_yaml(entry(removedIn="2027.1.1")), changes=["removed"])
        report = self.check(head, base)
        self.assertEqual(len(report.of("error")), 1)
        self.assertIn("`legacy.enabled` is marked removed in 2027.1.1 but is still in", messages(report)[0])
        self.assertEqual(report.of("error")[0].file, "charts/app/deprecations.yaml")

    def test_due_deprecation_is_a_warning(self):
        same = tree("2026.12.4", deps=deprecations_yaml(entry(what="`legacy.enabled`: the old switch")))
        report = self.check(same, same, today=datetime.date(2026, 12, 30))
        self.assertEqual(messages(report), [])
        due = [m for m in messages(report, "warning") if "is due for removal since 2026-12-30" in m]
        self.assertEqual(len(due), 1)
        self.assertEqual(d.Finding("warning", "f", "a, b%").command(), "::warning file=f::a, b%25")

    def test_not_due_yet(self):
        same = tree("2026.12.4", deps=deprecations_yaml(entry()))
        report = self.check(same, same, today=datetime.date(2026, 12, 29))
        self.assertFalse(any("due" in m for m in messages(report, "warning")))

    def test_new_deprecation(self):
        values = VALUES.replace("  # -- Old switch.", "  # -- DEPRECATED since 2026.11.3 (2026-11-30), removed not "
                                                      "before 2026-12-30: use `image.tag`.")
        good = entry(deprecatedIn="2026.11.3")
        head = tree("2026.11.3", values=values, deps=deprecations_yaml(good), changes=["deprecated"])
        self.assertEqual(self.check(head, today=datetime.date(2026, 11, 30)).findings, [])
        # deprecatedIn must be the version of the release that adds it
        head = tree("2026.11.3", values=values, deps=deprecations_yaml(entry(deprecatedIn="2026.11.1")),
                    changes=["deprecated"])
        self.assertIn("deprecatedIn must be the version of this release (2026.11.3)",
                      messages(self.check(head, today=datetime.date(2026, 11, 30)))[0])

    def test_recording_an_earlier_deprecation(self):
        announced = VALUES.replace("  # -- Old switch.", "  # -- DEPRECATED since 2026.11.2 (2026-11-30), removed not "
                                                         "before 2026-12-30: use `image.tag`.")
        base = tree("2026.11.5", values=announced)
        head = tree("2026.11.6", values=announced, deps=deprecations_yaml(entry()))
        self.assertEqual(self.check(head, base, today=datetime.date(2026, 12, 1)).findings, [])
        # announced before the policy, without the version
        announced_before = VALUES.replace("  # -- Old switch.", "  # -- DEPRECATED, use `image.tag`.")
        base = tree("2026.11.5", values=announced_before)
        head = tree("2026.11.6", values=announced, deps=deprecations_yaml(entry()))
        self.assertEqual(self.check(head, base, today=datetime.date(2026, 12, 1)).findings, [])
        # not announced by the published values.yaml: a backdated new deprecation
        base = tree("2026.11.5")
        head = tree("2026.11.6", deps=deprecations_yaml(entry()))
        self.assertIn("An earlier version is accepted only when", messages(self.check(head, base))[0])
        # a version that is not published yet
        base = tree("2026.11.1", values=announced)
        head = tree("2026.11.6", values=announced, deps=deprecations_yaml(entry()))
        self.assertIn("deprecatedIn must be the version of this release (2026.11.6), not 2026.11.2",
                      messages(self.check(head, base))[0])
        # nothing to verify it with
        base = tree("2026.11.5")
        head = tree("2026.11.6", deps=deprecations_yaml(entry(what="The `fast` mode", values=[])))
        report = self.check(head, base, today=datetime.date(2026, 12, 1))
        self.assertEqual(messages(report), [])
        self.assertIn("check that this version announced it", messages(report, "warning")[0])

    def test_new_deprecation_warnings(self):
        head = tree("2026.11.3", deps=deprecations_yaml(entry(deprecatedIn="2026.11.3")))
        report = self.check(head, today=datetime.date(2026, 12, 2))
        self.assertEqual(messages(report), [])
        warnings = " | ".join(messages(report, "warning"))
        self.assertIn("deprecatedOn 2026-11-30 is before today", warnings)
        self.assertIn("add a `kind: deprecated` entry", warnings)
        self.assertIn('start its `# --` comment with "DEPRECATED since 2026.11.3 (2026-11-30), removed not before '
                      '2026-12-30: use ..."', warnings)

    def test_missing_removed_change_is_a_warning(self):
        base = tree("2026.12.4", deps=deprecations_yaml(entry()))
        head = tree("2027.1.1", values=drop(VALUES, "  enabled: false"),
                    deps=deprecations_yaml(entry(removedIn="2027.1.1")))
        report = self.check(head, base)
        self.assertEqual(messages(report), [])
        self.assertTrue(any("`kind: removed`" in m for m in messages(report, "warning")))

    def test_remove_not_before_cannot_move_earlier(self):
        base = tree("2026.12.4", deps=deprecations_yaml(entry(removeNotBefore="2027-01-30")))
        head = tree("2026.12.5", deps=deprecations_yaml(entry()))
        report = self.check(head, base, today=datetime.date(2026, 12, 20))
        self.assertIn("removeNotBefore moved from 2027-01-30 to 2026-12-30", messages(report)[0])
        later = tree("2026.12.5", deps=deprecations_yaml(entry(removeNotBefore="2027-02-28")))
        self.assertEqual(messages(self.check(later, base, today=datetime.date(2026, 12, 20))), [])

    def test_kind_change_is_a_warning(self):
        values = VALUES.replace("  tag: \"\"", "  tag:\n    name: latest")
        report = self.check(tree("2026.11.3", values=values))
        self.assertEqual(messages(report), [])
        self.assertIn("`image.tag` changes from a scalar to a map", messages(report, "warning")[0])
        # null is no kind: filling a placeholder is fine
        values = VALUES.replace("nothing: null", "nothing:\n  a: 1")
        self.assertEqual(self.check(tree("2026.11.3", values=values)).findings, [])

    def test_without_schema_every_map_counts(self):
        base = tree(schema=None)
        values = VALUES.replace("    cpu: 500m\n", "    memory: 1Gi\n")
        report = self.check(tree("2026.11.3", values=values, schema=None), base)
        self.assertIn("`resources.limits.cpu` was removed", messages(report)[0])

    def test_schema_of_the_base_decides(self):
        # The pull request turns `legacy` into a free-form map and drops a key: the base described it.
        schema = json.loads(json.dumps(SCHEMA))
        schema["properties"]["legacy"] = {"type": "object"}
        report = self.check(tree("2026.11.3", values=drop(VALUES, "  mode: fast"), schema=schema))
        self.assertIn("`legacy.mode` was removed", messages(report)[0])

    def test_new_and_removed_charts(self):
        other = d.MemoryTree({"charts/other/Chart.yaml": chart_yaml("2026.11.1"),
                              "charts/other/values.yaml": "a: 1\n"})
        report, _ = d.run(other, tree(), TODAY)
        self.assertEqual(messages(report), [])
        self.assertIn("chart app is gone", messages(report, "notice")[0])


class Repository(unittest.TestCase):
    """The checker on this repository's own charts."""

    def git_available(self):
        try:
            subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], check=True, capture_output=True)
            return True
        except (OSError, subprocess.CalledProcessError):
            return False

    def test_git_tree_reads_the_charts(self):
        if not self.git_available():
            self.skipTest("not a git checkout")
        head = d.GitTree(ROOT, "HEAD")
        self.assertTrue(head.charts())
        self.assertEqual(set(head.charts()), set(d.WorkTree(ROOT).charts()))
        self.assertIsNotNone(head.read(f"charts/{head.charts()[0]}/Chart.yaml"))
        self.assertIsNone(head.read("charts/does-not-exist/values.yaml"))

    def test_no_false_positive_on_the_real_charts(self):
        if not self.git_available():
            self.skipTest("not a git checkout")
        head = d.GitTree(ROOT, "HEAD")
        report, charts = d.run(head, d.GitTree(ROOT, "HEAD"), TODAY)
        self.assertEqual([f for f in report.of("error") if f.file.endswith("values.yaml")], [])
        self.assertEqual(set(charts), set(head.charts()))
        for chart in charts.values():  # every real chart has structured values below the top level
            self.assertTrue(any(len(p) > 1 for p in d.structured_paths(chart.values, chart.schema)), chart.name)

    def test_bad_base_revision(self):
        if not self.git_available():
            self.skipTest("not a git checkout")
        out = io.StringIO()  # keep the ::error:: line out of the log: it would become an annotation
        with contextlib.redirect_stdout(out):
            self.assertEqual(d.main(["--base", "no-such-revision-xyz", "--root", str(ROOT)]), 2)
        self.assertIn("cannot read no-such-revision-xyz", out.getvalue())

    def test_summary(self):
        same = tree("2026.12.4", deps=deprecations_yaml(entry(), entry(id="gone", what="`legacy.mode`: x",
                                                                       removedIn="2027.1.1")))
        report, charts = d.run(same, None, datetime.date(2027, 1, 2))
        text = d.summary(charts, report, datetime.date(2027, 1, 2))
        self.assertIn("| app | `legacy.enabled`: the old switch | `image.tag` | 2026.11.2 (2026-11-30) | 2026-12-30 "
                      "| due for removal |", text)
        self.assertIn("| removed in 2027.1.1 |", text)


if __name__ == "__main__":
    unittest.main()
