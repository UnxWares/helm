# Django 3.2 security patches

Taiga 6.10 is pinned to Django 3.2, out of upstream support since April 2024. Debian keeps Django 3.2 in bookworm
and backports the security fixes to it. This directory holds those patches, applied in the image to the installed
Django 3.2.25 (only their `django/` part: tests and documentation are not installed).

## Origin

- Debian source package `python-django` `3:3.2.25-0+deb12u7` (bookworm-security, from the Debian LTS team),
  `debian/patches/`.
- `python-django_3.2.25-0+deb12u7.dsc`, signed on 2026-11-12 by Chris Lamb (Debian Developer, key
  `C2FE 4BD2 71C1 39B8 6C53 3E46 1E95 3E27 D431 1E58`, in the `debian-keyring`); it lists
  `python-django_3.2.25-0+deb12u7.debian.tar.xz` with SHA-256
  `77eef03a19da1e1f5c4f0dc8e75c7a5733dda3557c5e65d48aa800ecddbfdd9e`.
- `deb12u7` adds `0047-CVE-2026-108147.patch` (memory use of base64 file uploads in `MultiPartParser`) and
  `0048-CVE-2026-113593.patch` (cache keys that tell a missing `Vary` header from an empty one) to the patches of
  `deb12u6`, which are unchanged.
- The patches apply to `python-django_3.2.25.orig.tar.gz`, which is the PyPI sdist `Django-3.2.25.tar.gz`
  (SHA-256 `7ca38a78654aee72378594d63e51636c04b8e28574f5505dff630895b5472777`, also pinned in
  `../requirements.txt`).

The files are copied unchanged, in the order of Debian's `series`, except the packaging-only ones, left out:
`0001-disable-sources-in-sphinxdoc.diff`, `0002-use_debian_geoip_database_as_default.diff`,
`0004-Use-locally-installed-documentation-sources.patch`,
`0004-Set-the-default-shebang-to-new-projects-to-use-Pytho.patch` and
`0005-Use-usr-bin-env-python3-shebang-for-django-admin.py.patch`.

`9001-CVE-2026-8404.patch` is ours: a backport of django/django@d618d7ae4f (Cache-Control directives matched
case-insensitively in `UpdateCacheMiddleware`), which Debian has not released for 3.2 yet. Taiga uses `cache_page`.

`9002-CVE-2026-84429.patch` is ours too, after django/django@6ecd66e09a (5.2.18): a header value with many
separators inside a quoted parameter (`a/b; x=";;;;;;"`) was parsed in quadratic time. The advisory names
`parse_header_parameters()` of Django 4.2 and later and says that the older series were not evaluated; Django 3.2 has
the same loop in `django.http.multipartparser.parse_header()`, and in the stdlib `cgi.parse_header()` it calls for
the `Content-Type` of every request (Python 3.11 did not change `cgi`). Taiga reaches both without authentication:
every request parses its `Content-Type`, and Taiga's API framework parses each item of the `Accept` header and the
`Content-Type` with `parse_header()` (`taiga/base/api/utils/mediatypes.py`, `taiga/base/api/request.py`). With the
8 KB header lines that nginx and gunicorn accept, a request with a few such headers cost a backend worker about 0.1 s
of CPU, more without the gateway in front. Upstream replaced its parser with `email.message.Message`, which returns
other types and changes some edge cases; the patch keeps the parsers of Django 3.2 and removes the quadratic step
only (the quotes of a parameter are counted once, the line is not sliced at each parameter). `HttpRequest` parses its
`Content-Type` with a copy of `cgi.parse_header()` changed the same way. Debian has not released a fix for 3.2, and
scanners do not report the CVE for 3.2.

## Checked

- With the patches of `deb12u6` and `9001`: Django's whole test suite (SQLite) passes the same on Django 3.2.25
  with and without them, plus the regression tests they add; Taiga's whole test suite (1749 tests, on PostgreSQL 13
  and RabbitMQ, as its CI runs it) passes with and without them.
- `0047` and `0048` (`deb12u7`): their `django/` part applies without offset or fuzz after `0046`, and `9001`
  still applies unchanged after them. The end-to-end test of the taiga chart uploads attachments through the
  patched `MultiPartParser`.
- `9002`: applies without offset or fuzz after the whole series. Its two parsers give the same results as the ones
  they replace (Django 3.2.25's `parse_header()`, Python 3.11's `cgi.parse_header()`) on 78,000 random header lines
  made of separators, quotes, backslashes and the other characters of parameters, compared outside Django; a value
  with 8,000 separators inside quotes parses in about 1 ms instead of 15 ms, with 32,000 in 3 ms instead of 220 ms.
  The end-to-end test of the taiga chart goes through both parsers on every API request and attachment upload.
- The `django/` part of every patch applies to the Django 3.2.25 wheel installed by `requirements.txt`; the image
  build fails if one stops applying.

## Updating

When Debian publishes a new `python-django` security release for bookworm, download its `.dsc` and
`.debian.tar.xz` from `https://deb.debian.org/debian-security/pool/updates/main/p/python-django/`, check the
signature (`gpgv --keyring /usr/share/keyrings/debian-keyring.gpg *.dsc`) and the SHA-256 of the tarball against
the `.dsc`, copy the new patches here with `series`, update this file and `../.trivyignore`, and rebuild.
