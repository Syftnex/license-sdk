# License SDK

Client libraries for the Syftnex License Engine, available for Python and PHP.

Both libraries cover the same operations: activation, feature and limit
checks, grant synchronisation, usage reporting, update eligibility and
deactivation. License grants are signed with Ed25519 and verified locally,
so a product can keep working within its offline window when the license
service is unreachable.

| Package | Directory | Requirements |
| --- | --- | --- |
| `syftnex-sle` | [`python/`](python/) | Python 3.10 or later |
| `syftnex/sle` | [`php/`](php/) | PHP 8.1 or later, ext-sodium, ext-json |

## Installation

Download the package for your language from the
[latest release](https://github.com/Syftnex/license-sdk/releases/latest).

Python:

```bash
pip install syftnex_sle-1.0.1-py3-none-any.whl
```

PHP: place `syftnex-sle-php-1.0.1.zip` in a `packages/` directory and add it
as a Composer artifact repository:

```json
{
  "repositories": [{ "type": "artifact", "url": "packages/" }],
  "require": { "syftnex/sle": "1.0.1" }
}
```

Then run `composer update syftnex/sle`.

## Documentation

- [Python](python/README.md)
- [PHP](php/README.md)
- [Wire format](WIRE_FORMAT.md) — grant structure, endpoints and error codes
  shared by both libraries

## Tests

```bash
cd python/tests && python3 -m unittest discover -v
php php/tests/run.php
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
