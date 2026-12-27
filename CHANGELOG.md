# Changelog

All notable changes to the Syftnex License SDKs are recorded here. The
Python package (`syftnex-sle`) and the PHP package (`syftnex/sle`) share
one version number and are released together.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.4] - 2026-12-27

Documentation release. No SDK API, wire-format or signing-protocol
changes.

### Fixed

- Corrected the Python test command in the README to the subshell form
  that works from a clean checkout.
- Aligned licence metadata in the bundled SDK copies to Apache-2.0.

## [1.0.3] - 2026-12-27

Packaging release. No SDK API, wire-format or signing-protocol changes.

### Added

- Automated publishing: Python distributions are published to PyPI with
  Trusted Publishing (OIDC, no stored API token) and the PHP package is
  registered with Packagist from this repository.
- Root `composer.json` so Packagist can serve `syftnex/sle` directly from
  the monorepo, with versions derived from Git tags.
- Continuous integration for Python 3.10–3.14 and PHP 8.1–8.5, including
  package build validation and clean-environment install smoke tests.
- `docs/PUBLISHING.md` with the one-time PyPI/Packagist setup and the
  release procedure.

### Fixed

- `syftnex_sle.__version__` now matches the package version. It reported
  `1.0.0` in the 1.0.1 and 1.0.2 distributions.

## [1.0.2] - 2026-12-27

### Fixed

- Grace-period grants stay usable until `grace_until`; a failed sync never
  revives an expired grant.
- PHP canonical JSON encoding preserves zero fractions (`45.0` never
  degrades to `45`) at the cache and request-body sites, so signed grants
  verify after a restart.
- Cloud tenant grants (`for_tenant` / `forTenant`) verify product and
  tenant binding locally.

## [1.0.1] - 2026-12-27

### Changed

- License changed to Apache License 2.0 for both SDKs.

## [1.0.0] - 2026-12-27

### Added

- Initial release: Python and PHP clients covering activation, signed
  Ed25519 grant verification, feature and limit checks, synchronisation,
  usage reporting, update eligibility and deactivation, for self-hosted
  installations and SaaS tenants.
