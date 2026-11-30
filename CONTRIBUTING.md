# Contributing to UnxWares Helm Charts

Thank you for your interest in contributing to UnxWares Helm Charts! We welcome contributions from the community and appreciate your help in making our charts better.

## Table of Contents

- [Code of Conduct](#code-of-conduct)
- [How Can I Contribute?](#how-can-i-contribute)
- [Getting Started](#getting-started)
- [Development Workflow](#development-workflow)
- [Deprecation policy](#deprecation-policy)
- [Chart Guidelines](#chart-guidelines)
- [Testing](#testing)
- [Documentation](#documentation)
- [Submitting Changes](#submitting-changes)
- [Review Process](#review-process)
- [Releases and Signing](#releases-and-signing)

## Code of Conduct

By participating in this project, you agree to maintain a respectful and inclusive environment. We expect all contributors to:

- Be respectful and considerate in communication
- Welcome newcomers and help them get started
- Accept constructive criticism gracefully
- Focus on what's best for the community
- Show empathy towards other community members

## How Can I Contribute?

There are many ways to contribute to this project:

### Reporting Bugs

If you find a bug in one of our charts:

1. **Check existing issues** to see if it's already reported
2. **Create a new issue** with a clear title and description
3. Include the following information:
   - Chart name and version
   - Kubernetes version
   - Helm version
   - Steps to reproduce
   - Expected behavior vs actual behavior
   - Relevant logs or error messages
   - Your `values.yaml` configuration (sanitize sensitive data)

### Suggesting Enhancements

We welcome feature requests and suggestions:

1. **Check existing issues** to avoid duplicates
2. **Open a new issue** with the "enhancement" label
3. Clearly describe:
   - The problem you're trying to solve
   - Your proposed solution
   - Any alternative solutions you've considered
   - How this benefits other users

### Improving Documentation

Documentation improvements are always welcome:

- Fix typos or unclear explanations
- Add examples and use cases
- Improve existing documentation
- Translate documentation (if applicable)

### Contributing Code

Code contributions are highly valued:

- Fix bugs
- Implement new features
- Improve chart templates
- Add tests
- Optimize performance

## Getting Started

### Prerequisites

Before contributing, ensure you have:

- [Git](https://git-scm.com/) installed
- [Helm](https://helm.sh/) 3.18+ or 4 (CI tests both)
- [helm-docs](https://github.com/norwoodj/helm-docs) 1.14.2 and the
  [helm-values-schema-json](https://github.com/losisin/helm-values-schema-json) plugin 2.6.1, to regenerate READMEs and schemas
- [kubeconform](https://github.com/yannh/kubeconform) to validate rendered manifests
- Optionally [chart-testing](https://github.com/helm/chart-testing) and [kind](https://kind.sigs.k8s.io/) to run the CI install tests locally
- Basic understanding of Helm charts and Kubernetes

### Fork and Clone

1. **Fork the repository** on GitHub
2. **Clone your fork** locally:

```bash
git clone https://github.com/YOUR_USERNAME/helm.git
cd helm
```

3. **Add upstream remote**:

```bash
git remote add upstream https://github.com/UnxWares/helm.git
```

4. **Create a feature branch**:

```bash
git checkout -b feature/your-feature-name
```

## Development Workflow

### 1. Make Your Changes

Edit the relevant files in the `charts/` directory. Common changes include:

- Modifying templates in `charts/<chart-name>/templates/`
- Updating default values in `charts/<chart-name>/values.yaml`
- Updating chart metadata in `charts/<chart-name>/Chart.yaml`
- Improving documentation in `charts/<chart-name>/README.md`

### 2. Test Your Changes

Always test your changes before submitting:

```bash
# Lint with the default values and every CI values file
helm lint --strict charts/<chart-name>
helm lint --strict charts/<chart-name> -f charts/<chart-name>/ci/default-values.yaml

# Render and validate against the Kubernetes schemas (all charts, the oldest supported and the current Kubernetes)
.github/scripts/kubeconform.sh 1.27.16 1.37.3

# The deprecation policy: no value removed without a due deprecation (compared with the main branch of upstream)
.github/scripts/deprecations.py --base upstream/main

# What CI runs on a kind cluster: install every changed chart with each ci/*-values.yaml, then `helm test`
ct lint --config ct.yaml
ct install --config ct.yaml --excluded-charts laravel-generic,openeverest-database-tools
```

### 3. Update Version

**IMPORTANT**: All charts in this repository follow a **calendar-based versioning scheme**.

#### Version Format

```
year.month.version_number
```

- **Year**: 4-digit year (e.g., `2026`)
- **Month**: Month number without leading zero (e.g., `3` for March, `12` for December)
- **Version Number**: Sequential number starting from 1 for each month

#### Examples

- `2026.3.1` - First version released in March 2026
- `2026.3.2` - Second version released in March 2026 (even if released on March 28th)
- `2026.4.1` - First version released in April 2026

#### How to Increment Versions

1. **Same month as last release**: Increment the version number
   - If last version was `2026.3.5`, next version is `2026.3.6`

2. **New month**: Reset version number to 1
   - If last version was `2026.3.5` in March, first April version is `2026.4.1`

3. **Update Chart.yaml**:
   ```yaml
   # charts/<chart-name>/Chart.yaml
   version: 2026.3.2  # Increment according to calendar versioning
   ```

#### When to Create a New Version

Create a new version for:
- Bug fixes
- New features
- Documentation updates (optional, use judgment)
- Security patches
- Dependency updates
- Deprecations, and the removals they announced (see the [Deprecation policy](#deprecation-policy))

**Note**: The version number does not tell the size of a change. Compatibility comes from the
[Deprecation policy](#deprecation-policy): an upgrade with the same values file keeps working, and what changes is
listed in the `artifacthub.io/changes` annotation and the README "Upgrading" section.

### 4. Update Documentation

Chart READMEs and `values.schema.json` are generated, never edited by hand:

- describe each value with a `# --` comment on the line above it (it becomes the README table and the schema
  description), and constrain it with an inline `# @schema` annotation when useful (`enum:[a, b]`, `type:[string, null]`,
  `skipProperties:true` for free-form Kubernetes objects such as `resources` or probes)
- write the prose in `README.md.gotmpl`, including the "Upgrading" notes (default changes, the value that keeps the
  old behaviour) and the "Deprecations" section (see the [Deprecation policy](#deprecation-policy))
- run `./generate-schemas.sh <chart-name>` and commit the result: CI fails when the generated files are out of date
- list the release's changes in the `artifacthub.io/changes` annotation of `Chart.yaml` (replace the previous list:
  Artifact Hub shows it per version), set `artifacthub.io/containsSecurityUpdates: "true"` when the release fixes CVEs,
  and keep `artifacthub.io/images` in sync with the images the chart deploys (the CVE watch reads it)

## Deprecation policy

People run these charts in production, often from GitOps tools that upgrade them unattended. The rule: **an upgrade
from the current release with the same values file keeps working.** Nothing is removed or changed under people's
feet: what goes away is deprecated first, keeps working while deprecated, and is removed in a chart version published
at least 30 days after the version that deprecated it, the way Kubernetes and PHP deprecate their APIs.

### What counts as a breaking change

- a value removed or renamed, including one moved under another key;
- a value whose type or meaning changes: a string that becomes a map, a unit that changes, a boolean whose sense
  is inverted, an optional value that becomes required, a value that is no longer read;
- an upgrade that fails or needs a manual step: a change to an immutable field (selector labels, `volumeClaimTemplates`,
  a Service's `clusterIP`), a resource renamed so that Helm deletes it and creates a new one, a new required value;
- the data layout: a data path, a mount point, a volume or PVC name, the user that owns the files, a database
  migration that cannot be rolled back;
- a major version of the application or of a bundled dependency (PostgreSQL 17 to 18, Valkey 8 to 9...);
- a removed feature.

These go through the deprecation route below, or are opt-in.

### Default changes

A new default is fine when an upgrade with the same values file keeps working: an image provider for the same
application version (`imageProvider`), a patch or minor application update, a stricter but compatible security
context, a new optional feature. Announce each one:

- in `artifacthub.io/changes` (`kind: changed`, or `added`, `security`);
- in the README "Upgrading" notes of the release, with the value to set to keep the old behaviour.

When a chart moves its default image to another repository (an UnxWares image, or an official image that moved),
values that set a tag or a digest without a repository keep the previous default repository: those tags and digests
were written for it and may not exist in the new one. Only an empty tag and digest follow the new default. Pinning a
build of the new repository then needs the repository set too; say so in the README. Cover the case in the chart's
unit tests: a tag alone and a digest alone render the previous repository, a repository with a tag renders the new
one.

### Deprecating

In the release that introduces the replacement, the old value keeps working (the templates translate it to the new
way) and is marked deprecated in five places:

1. `values.yaml`: the helm-docs comment of the value starts with

   ```yaml
   # -- DEPRECATED since 2026.11.3 (2026-11-30), removed not before 2026-12-30: use `new.value.path`.
   ```

   with the chart version that deprecates it, its publication date and that date plus 30 days (or later). The README
   table and the schema description show it.
2. `templates/NOTES.txt`: a `WARNING: <value> is deprecated ...` line, printed when the deprecated value is set.
3. `README.md.gotmpl`: a "Deprecations" section listing the active deprecations (value, replacement, deprecated
   since, removed not before).
4. `Chart.yaml`: a `kind: deprecated` entry in `artifacthub.io/changes`.
5. `charts/<chart>/deprecations.yaml` (create it if the chart has none), one entry per deprecated item:

   ```yaml
   # Deprecations of this chart: see CONTRIBUTING.md, "Deprecation policy".
   deprecations:
     - id: kebab-case-id
       what: "`old.value.path`: what it does"
       replacement: "`new.value.path`"
       deprecatedIn: "2026.11.3"
       deprecatedOn: "2026-11-30"
       removeNotBefore: "2026-12-30"
       removedIn: null
   ```

   | Field | Content |
   |-------|---------|
   | `id` | A kebab-case name, unique in the file, that never changes |
   | `what` | What is deprecated. When it is a value, start with its path in backquotes and a colon: the check reads the paths there (`` `a.b`: ``, `` `a.b`, `a.c`: ``) |
   | `replacement` | What to use instead, or `null` when nothing replaces it |
   | `deprecatedIn` | The chart version that deprecates it: the version of the pull request |
   | `deprecatedOn` | The date that version is published (`YYYY-MM-DD`), in the month of `deprecatedIn` |
   | `removeNotBefore` | `deprecatedOn` plus 30 days, or later; a published date can only move later |
   | `removedIn` | `null` while deprecated, then the chart version that removes it |
   | `values` | Optional: the value paths it covers, when `what` does not start with them (e.g. a whole map: `[legacy]`) |

Add unit tests showing that the deprecated value still works. A deprecation announced before this policy existed can
be recorded with its original `deprecatedIn` and dates, as long as the published `values.yaml` already marks the value
`DEPRECATED`.

A meaning is deprecated the same way as a key, when the values stay but what they select changes. Record it in
`deprecations.yaml` with `values: []` and a `what` that does not start with a value path, so that the check treats no
key as deprecated. The release that deprecates it keeps the old meaning, and its NOTES print a `WARNING` when a values
file relies on it; a release published on or after `removeNotBefore` switches to the new meaning and sets `removedIn`.
For example, the charts that moved their default image to a UnxWares image before the rule of
[Default changes](#default-changes) existed send a tag or digest set without a repository to the UnxWares image.
Sending it to the official image instead changes what such values mean, so these charts deprecate the current meaning
(`what`: "A tag or digest set without a repository selects the UnxWares image (`imageProvider`)", `values: []`), warn
when a tag or digest is set without its repository, and switch to the official image in a release published from
`removeNotBefore` on.

### Removing

A deprecated item is removed only in a chart version published **at least 30 days after the version that deprecated
it**: the 30 days count from the publication date of the deprecating version (`deprecatedOn`), and `removeNotBefore`
is the first day a release may remove it. Nothing is removed automatically when the date passes: the check reports the
deprecation as due, and the next release of the chart removes it. That release:

- removes the value and its translation from the templates, the NOTES warning and the "Deprecations" line of the
  README, and adds an "Upgrading" note saying what to set instead;
- adds a `kind: removed` entry to `artifacthub.io/changes`;
- sets `removedIn` to its version and keeps the entry in `deprecations.yaml`, as the history.

### Major application versions

A new major version of the application or of a bundled dependency is opt-in: the chart offers it through a value,
with documented migration steps (backup, upgrade path, how to roll back), and never moves existing installs to it on
an upgrade. Patch and minor releases are the default updates. Making a new major version the default later is itself a
default change that would break upgrades: it goes through the deprecation route, announced at least 30 days ahead,
with the value that keeps the previous major version.

### The check

`.github/workflows/compatibility.yaml` runs `.github/scripts/deprecations.py` on every pull request, every push to
main and every Tuesday. It fails when:

- a `deprecations.yaml` is not well formed (fields, ids, ISO dates, chart versions), when `removeNotBefore` is less
  than 30 days after `deprecatedOn`, or when `deprecatedIn` is not a version of the month of `deprecatedOn`;
- a value key path of `values.yaml` on main is missing from the pull request without a deprecation of the chart whose
  `removedIn` is the pull request's chart version and whose `removeNotBefore` has come. Key paths are the keys of the
  nested maps that `values.schema.json` describes: a key whose value is `{}`, `[]` or `null` counts; the content of
  lists and of free-form maps (empty maps and `# @schema skipProperties:true` ones, such as `resources`, probes and
  security contexts) does not;
- an entry is marked removed while its value is still in `values.yaml`, or removed before its `removeNotBefore`;
- a new entry is not deprecated in the pull request's chart version, or a published `removeNotBefore` moves earlier.

It warns (annotations, without failing) about due deprecations, a value whose kind changes (map, list, scalar), a
`values.yaml` comment that does not start with the `DEPRECATED since ...` sentence, and a missing `kind: deprecated`
or `kind: removed` entry in `artifacthub.io/changes`. Its unit tests are in `.github/scripts/tests/`.

The check sees the values, not their meaning: a changed meaning, a renamed resource or a new data layout pass it.
Reviewers check those, with the compatibility box of the pull request template.

## Chart Guidelines

### Chart Structure

Follow the standard Helm chart structure:

```
charts/<chart-name>/
├── Chart.yaml           # Chart metadata and Artifact Hub annotations
├── values.yaml          # Default values, documented with `# --` comments
├── values.schema.json   # Generated by ./generate-schemas.sh
├── README.md.gotmpl     # README template
├── README.md            # Generated by ./generate-schemas.sh
├── LICENSE.md
├── .helmignore          # Excludes ci/ and README.md.gotmpl from the package
├── ci/                  # Values files used by CI (lint, kubeconform, ct install)
│   └── default-values.yaml
└── templates/
    ├── _helpers.tpl
    ├── NOTES.txt
    ├── tests/           # `helm test` pods
    └── ...
```

### Best Practices

#### Values Files

- Use clear, descriptive parameter names
- Provide sensible defaults
- Add comments explaining each parameter
- Group related parameters together
- Use proper YAML formatting and indentation

```yaml
# Good example
database:
  # -- Database engine.
  type: postgresql # @schema enum:[postgresql, mysql]
  # -- Database host.
  host: ""
  # -- Existing Secret holding the password (key `password`). Leave empty to generate one.
  existingSecret: ""
```

#### Templates

- Use `_helpers.tpl` for reusable template snippets
- Include proper labels and annotations
- Support common Kubernetes features (resources, nodeSelector, tolerations, etc.)
- Make templates flexible with conditionals
- Use proper indentation (2 spaces)

```yaml
# Good example
{{- if .Values.serviceAccount.create -}}
apiVersion: v1
kind: ServiceAccount
metadata:
  name: {{ include "chart.serviceAccountName" . }}
  labels:
    {{- include "chart.labels" . | nindent 4 }}
{{- end }}
```

#### Security

- Never ship default passwords: generate secrets once (`lookup` + `randAlphaNum`) so they survive upgrades, accept an
  `existingSecret`, and pass them to containers with `secretKeyRef`, never as plain `value:` entries or in ConfigMaps
- Pin image tags (or digests) and list them in `artifacthub.io/images`; prefer the variant with the fewest CVEs
- Run as non-root with numeric `runAsUser`/`runAsGroup`, `readOnlyRootFilesystem: true` (with `emptyDir` volumes for
  the paths that must be writable), `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]` and seccomp
  `RuntimeDefault`. When an upstream image must start as root, add back only the capabilities it needs and explain
  why in `values.yaml`
- Set `automountServiceAccountToken: false` unless the workload calls the Kubernetes API, and keep RBAC least-privilege
- Offer an optional NetworkPolicy, and probes on a real health endpoint

#### Documentation

The README is the page people read on Artifact Hub before installing: it must let them install, configure, secure,
operate, upgrade and troubleshoot the chart without reading the templates. Every chart README follows the same
sections, in this order (skip one only when it does not apply):

1. Introduction: what the application is, what the chart deploys, who maintains it
2. Features
3. Architecture: workloads, Services and ports, volumes and what they hold, Secrets and ConfigMaps, optional parts
   and the value that enables each
4. Images: default images, `imageProvider` when the chart has one, digest pinning, link to the CVE watch issue (no
   vulnerability counts in READMEs: they change all the time)
5. Requirements
6. Installation, with the signature check
7. Configuration, one subsection per topic (persistence, database, exposure, TLS, secrets, SSO, resources,
   scheduling, NetworkPolicy, monitoring...)
8. Examples: complete values files for the common setups
9. Security: defaults, what is exposed, caveats
10. Testing: exactly what CI checks for this chart, and what it does not
11. Operations: backup and restore, scaling limits, logs
12. Upgrading: one note per release with something to do
13. Troubleshooting
14. Uninstalling: what is kept (PVCs, Secrets) and how to remove it deliberately
15. The values table, then License and Credits

Rules: write in English, plainly, without marketing or comparisons with other charts; never use the em dash
character; only describe what the templates actually do; every values example must render with `helm template` and
pass kubeconform.

## Testing

Every pull request runs `.github/workflows/lint-test.yaml`:

- `helm lint --strict` with Helm 3 and Helm 4, on the default values and each `ci/*-values.yaml`
- kubeconform on Kubernetes 1.27 (the oldest version the charts support, `kubeVersion`) and 1.37, each rendering made
  for that version (`helm template --kube-version`), including CRDs (ServiceMonitor, HTTPRoute) through the CRDs
  catalog
- chart-testing: `ct lint` (yamllint, version increment) and `ct install` on kind, with `helm test`
- `ah lint` for the Artifact Hub metadata
- a check that `values.schema.json` and `README.md` match `./generate-schemas.sh`

`.github/workflows/compatibility.yaml` checks the [Deprecation policy](#deprecation-policy) on every pull request.

`laravel-generic` cannot start without your application image: chart-testing does not install it, the end-to-end
test below does, with a Laravel test application built in CI.
`openeverest-database-tools` needs the OpenEverest operator: chart-testing does not install it, the end-to-end test
below does.

### End-to-end tests

`.github/workflows/e2e.yaml` checks what an application actually does, not only that its pods start. Each chart job
builds the UnxWares images of the commit, loads them into kind, installs the chart next to real dependencies, then a
script under `.github/scripts/` drives the application and checks its answers. A job runs on pull requests that touch
its chart, its images or its scripts, on every push to main and every Tuesday.

| Chart | What the test does |
|-------|--------------------|
| `openeverest-database-tools` | Real PostgreSQL, MySQL and MongoDB servers and a stand-in for the operator; the Jobs run, then the application users log in and their rights, missing rights and init scripts are checked, before and after a password rotation |
| `cloudreve` | `helm test`, then sign-up of the first (admin) account, login, upload, listing, download of the same content, thumbnail generation; WebDAV: a read-only account reads but cannot write (PROPPATCH included), an account scoped to a folder writes into it and cannot reach the files outside it through `..` |
| `taiga` | `helm test`, then a superuser created with `manage.py` logs in, creates a project and a user story and reads them back, gets the change on the events websocket, uploads and downloads an attachment through its signed URL (refused without it), invitation token random and refused once expired; periodic tasks sent once with two workers; only the gateway reachable from outside the release (NetworkPolicies); an upgrade to another chart version with the same values that changes no pod template, then a gateway setting that restarts the gateway only; uninstall and reinstall on the kept Secret and volumes, then the same checks |
| `kener` | On the Kener image of the commit: `helm test`, then the Kener release checked, sign-up of the first account (a second one refused), login, API key, monitor and status page created through the REST API, the monitor run and shown operational, an incident of a hidden monitor kept off the public pages until made global, custom eval code run in the sandbox, evals reading the environment or looping forever stopped, Valkey password and NetworkPolicies, then a reinstall that keeps the account and the API key; the same checks on a second release under the `/status` base path, on the `/status` build of the image |
| `excalidash` | `helm test`, then onboarding with the setup code of the backend logs, login, drawing created, listed, exported and accepted by the import check, `Secure` cookies behind TLS, NetworkPolicy, then a reinstall that keeps the session and the drawing; a hybrid-mode release whose first administrator registers with the setup code issued at startup; a `helm upgrade` from the chart of the base commit with the same values that keeps the account, session and drawing |
| `fossflow` | Server storage and browser-only releases in a `restricted` namespace; `helm test`, then a diagram created, listed, read back, updated and kept across a pod replacement, no CORS header for other sites, the browser-only app served, and from other pods: backend port closed, NetworkPolicy enforced |
| `bind9` | In a `restricted` Pod Security namespace: `helm test`, then from other pods the records of two zones over UDP and TCP, refused transfers, other zones and version, named as uid 53 without capabilities, DNS-only Service, `bind_up 1` from an allowed pod and no metrics from another pod |
| `powerdns` | Real PostgreSQL (TLS checked with a CA from `extraVolumes`) and MySQL, three releases in a `restricted` namespace: `helm test`, then API key refusals, zone created and changed through the API, answers of the authoritative server and the recursor from another pod, again after a restart, NetworkPolicy on the API |
| `laravel-generic` | A Laravel 13 test application built in CI (`.github/e2e/laravel-app`), FrankenPHP with SQLite and PHP-FPM + nginx with a real PostgreSQL, in a `restricted` namespace: `helm test`, then the runtime that answers, uid and read-only root filesystem, the generated APP_KEY in every pod, migrations (init container or hook Job), a note written and read back decrypted, session, cache, a queued job run by the queue worker that writes files served by the web pod, the scheduler, PHP-FPM closed to other pods (NetworkPolicy), then a reinstall that keeps the APP_KEY, the session, the files and the data |

`laravel-generic` has no image of its own: its job builds the Laravel test application of `.github/e2e/laravel-app`
(pinned skeleton commit and `composer.lock`, one Docker target per runtime), which is never published.

To add one: write `.github/scripts/<chart>-e2e.sh` (it receives the namespace and the release name, fails on the
first wrong answer and prints one `ok:` line per check), add the chart's paths to the `changes` job, and add a job that
builds the images, loads them into kind, installs the chart and runs the script. Never drive a destructive action of
the application from `helm test`: people run it on their real instance. Run a test locally with kind
(`KIND_EXPERIMENTAL_PROVIDER=podman` works rootless), loading the images with `kind load image-archive`.

### Integration Testing

Test in a real Kubernetes cluster:

```bash
# Install the chart
helm install test-release charts/<chart-name> -n test-namespace --create-namespace

# Verify resources are created
kubectl get all -n test-namespace

# Test functionality
# (specific to your chart)

# Clean up
helm uninstall test-release -n test-namespace
kubectl delete namespace test-namespace
```

### Unit tests

`.github/workflows/unit.yaml` runs the [helm-unittest](https://github.com/helm-unittest/helm-unittest) suites
(`charts/<chart>/tests/*_test.yaml`) of every chart that has them, on pull requests touching `charts/`, every push to
main and every Tuesday; charts without a `tests/` directory are skipped. A suite renders the templates with given
values, without a cluster, and checks the result: security contexts and their defaults, image selection
(`imageProvider`), required values and their error messages, Secrets and their keep policy, probes, NetworkPolicy,
container env, and the README examples. Keep `/tests/` in the chart's `.helmignore`, with the leading slash: a plain
`tests/` would also leave `templates/tests/` (the `helm test` pods) out of the package.

```bash
# CI uses helm-unittest 1.3.0, from its release tarball checked against a pinned SHA-256
helm unittest --strict charts/<chart-name>
```

### Results page

<https://helm.unxwares.studio> shows, for each chart, the latest result of each kind of test with the run it comes
from, and compares each UnxWares image with the official image it replaces (`images/upstream.yaml`).
`.github/workflows/site.yaml` rebuilds it after the test, image, CVE and release workflows and every 6 hours:
`.github/scripts/site-collect.py` reads the runs, job logs and artifacts through the GitHub API (read only), and
`.github/scripts/site.py` writes the page and `status.json`, which are committed to gh-pages only when they changed.
It reads the `ok:` lines of the end-to-end jobs: keep one job per chart, named after the chart.

## Submitting Changes

### Commit Guidelines

Write clear, descriptive commit messages:

```bash
# Good commit messages
git commit -m "feat(bind9): add support for zone transfer notifications"
git commit -m "fix(openeverest-database-tools): correct ArgoCD sync wave annotation"
git commit -m "docs(cloudreve): update storage configuration examples"
git commit -m "chore(kener): bump version to 2026.3.2"

# Use conventional commit format
# <type>(<scope>): <subject>
#
# Types: feat, fix, docs, style, refactor, test, chore
# Scope: chart name (bind9, cloudreve, excalidash, fossflow, kener, laravel-generic,
#        openeverest-database-tools, powerdns, taiga) or ci, docs
```

### Push Your Changes

```bash
git push origin feature/your-feature-name
```

### Open a Pull Request

1. Navigate to the [original repository](https://github.com/UnxWares/helm)
2. Click "New Pull Request"
3. Select your fork and branch
4. Fill in the PR template with:
   - Clear description of changes
   - Related issue numbers (if applicable)
   - Testing performed
   - Screenshots (if relevant)
   - Compatibility: what an upgrade changes (defaults, deprecations, removals)

### Pull Request Template

The template in `.github/PULL_REQUEST_TEMPLATE.md` is filled in automatically when you open the pull request.

## Review Process

### What to Expect

1. **Automated Checks**: CI/CD pipelines will run automated tests
2. **Maintainer Review**: A maintainer will review your PR
3. **Feedback**: You may receive feedback or change requests
4. **Approval**: Once approved, your PR will be merged

### Review Criteria

Maintainers will check for:

- Code quality and best practices
- Test coverage and functionality
- Documentation completeness
- Backwards compatibility (the [Deprecation policy](#deprecation-policy))
- Security considerations
- Adherence to chart guidelines

### Response Time

- We aim to respond to PRs within 3-5 business days
- Complex changes may require more time for review
- Feel free to ping maintainers if you haven't heard back in a week

## Releases and Signing

Merging into `main` runs `.github/workflows/release.yaml`: chart-releaser packages every chart whose version changed,
signs it with the **UnxWares Helm Charts** OpenPGP key, uploads the package and its `.prov` file to a GitHub release,
and updates `index.yaml` on GitHub Pages together with `artifacthub-repo.yml` and `pgp-public-key.asc`.

The signing key is stored in two repository secrets: `HELM_SIGNING_KEY` (the base64 of
`gpg --export-secret-keys <fingerprint>`) and `HELM_SIGNING_PASSPHRASE`. The release fails when they are missing,
so an unsigned package is never published. To rotate the key: create a new RSA key (Helm cannot use ed25519 keys),
update both secrets, `pgp-public-key.asc`, the fingerprint in `SECURITY.md`, `README.md` and the
`artifacthub.io/signKey` annotation of every chart.

## Verified Publisher Status

This repository is configured as a **Verified Publisher** on Artifact Hub. To maintain this status:

### What Is Verified Publisher?

The "Verified Publisher" badge on Artifact Hub indicates that the repository publisher owns or has control over the repository. This helps users trust the authenticity of the charts.

### Maintaining Verification

1. **Do not modify** the `artifacthub-repo.yml` file unless you're updating maintainer information
2. The `repositoryID` field must match the ID shown in the [Artifact Hub Control Panel](https://artifacthub.io/control-panel)
3. The file is automatically deployed to GitHub Pages during releases

### Troubleshooting Verification

If the verified badge doesn't appear:

1. **Check Repository ID**: Ensure `repositoryID` in `artifacthub-repo.yml` matches your Artifact Hub repository ID
2. **Verify File Location**: The file must be served at `https://helm.unxwares.studio/artifacthub-repo.yml`
3. **Trigger Re-scan**: Make a change to any chart to trigger a new release (updates `index.yaml`)
4. **Wait for Processing**: Artifact Hub processes repositories periodically; verification may take a few minutes

### Adding New Maintainers

To add a new maintainer to the verified publisher list, update `artifacthub-repo.yml`:

```yaml
owners:
  - name: New Maintainer Name
    email: email@unxwares.com
```

Then create a pull request with the changes.

## Getting Help

If you need help or have questions:

- **General Questions**: opensource@unxwares.com
- **Security Issues**: security@unxwares.com
- **GitHub Discussions**: Open a discussion on GitHub
- **Issues**: Create an issue for bugs or feature requests

## License

By contributing to this project, you agree that your contributions will be licensed under the MIT License.

---

Thank you for contributing to UnxWares Helm Charts! Your efforts help make Kubernetes deployments easier for everyone.
