# Contributing

Bug reports and pull requests are welcome. Branch from `develop` and open the pull request
against it.

1. Read [docs/architecture.md](docs/architecture.md), mainly "Decisions worth knowing" and
   "Hot update".
2. Run the [tests](docs/architecture.md#tests) and `uvx ruff check .`; CI runs the same, plus
   Home Assistant's hassfest and the HACS validation.
3. Add a line under "Unreleased" in [CHANGELOG.md](CHANGELOG.md) if users will notice the change.

A new language is one file: copy `custom_components/xiaomi_x20_map/translations/en.json` and
translate the values, keeping the keys and `{placeholders}`.

[How to release](docs/architecture.md#release)
