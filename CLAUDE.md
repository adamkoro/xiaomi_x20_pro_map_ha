# Xiaomi X20 Pro Map

Home Assistant custom integration: a map camera for `xiaomi.vacuum.d102gl`, on top of
`xiaomi_home`. Read `docs/architecture.md` before changing code, and `docs/research.md` before
guessing about Xiaomi's protocol.

## Commands

```sh
uv run --no-project --with pillow --with cryptography python tests/test_map.py
uv run --no-project --with requests python tests/test_micloud.py
uv run --no-project --with pytest-homeassistant-custom-component --with PyTurboJPEG \
  python -m pytest --asyncio-mode=auto tests/test_ha.py
uvx ruff check .
docker run --rm -v "$PWD":/github/workspace ghcr.io/home-assistant/hassfest
```

Run all of them after any code change; there is no CI. **No GitHub workflows**: the owner
doesn't want them. No robot or HA instance is available here: say what was
only tested with fakes.

## Rules

- **An update must not need a Home Assistant restart.** `__init__.py` re-imports the code. Keep
  no state in module globals, and keep `test_update_without_restart` passing. If a change can't
  avoid a restart (new requirement or dependency, config entry `VERSION` bump), say so.
- Never log, raise or put in attributes: password, tokens, signed URLs, account `uid`.
- `map.py` and `micloud.py` are blocking and import nothing from Home Assistant. Call them
  through the executor.
- No new entries in `requirements`: Pillow, cryptography and requests come with HA core.
- Link to Xiaomi Home's device with `device_entry`, never `device_info`.
- Check HA APIs in the source of the current release, not from memory; no deprecated ones.
  Minimum version: `hacs.json`.
- `translations/en.json` and `hu.json` must have the same keys and placeholders.
- User-visible change: add it to `CHANGELOG.md` and update `docs/usage.md`.
- Code ported from another project: check its license and add it to
  `custom_components/xiaomi_x20_map/THIRD_PARTY_LICENSES.md` (HACS installs only that folder).
  No images, logos or text from Xiaomi or anyone else.
- The map file and Xiaomi's answers are untrusted: bound sizes and numbers (`_num`, `_items`),
  and pass text through `_redact` before it reaches an attribute or log.
- No real device IDs, account IDs or floor plans in tests or docs.

## Git

`main` is the only long-lived branch. HACS installs the latest GitHub release;
how to make one: `docs/architecture.md`, "Release". Commits and tags are SSH-signed.
