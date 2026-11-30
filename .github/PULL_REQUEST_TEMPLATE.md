## Description

<!-- What does this change and why? -->

## Related issues

<!-- Fixes #123 -->

## Checklist

- [ ] Chart `version` bumped following calendar versioning (`year.month.number`)
- [ ] `artifacthub.io/changes` annotation updated in `Chart.yaml`
- [ ] `artifacthub.io/images` annotation matches the images in `values.yaml`
- [ ] `values.schema.json` regenerated (`./generate-schemas.sh`) and README updated
- [ ] `helm lint --strict` and `ct lint --config ct.yaml` pass locally
- [ ] Compatibility ([deprecation policy](https://github.com/UnxWares/helm/blob/main/CONTRIBUTING.md#deprecation-policy)):
      an upgrade from the current release with the same values file keeps working. No value is removed, renamed or
      changed in type or meaning without a deprecation (`values.yaml` comment, NOTES warning, README "Deprecations",
      `kind: deprecated`, `deprecations.yaml`); removals only once `removeNotBefore` has come; a new major application
      version is opt-in; default changes are in `artifacthub.io/changes` and the README "Upgrading" notes

## Compatibility

<!-- What an upgrade from the current release changes (default changes and the value that keeps the old behaviour,
deprecations, removals, migration steps), or "Nothing changes for existing installs". -->
