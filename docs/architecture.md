# Architecture

## Data flow

```
xiaomi_home (OAuth)                          legacy Mi-account API (micloud.py)
  p10.1 map object name ──────────────────────► signed file URL
  (pushed after every upload)                        │ download
                                                     ▼
                           map.py: AES → zlib → JSON → image (map, path, dock, robot)
                                                     │
                                                     ▼
                                              camera.py → PNG
```

| File | Role |
|---|---|
| `__init__.py` | entry setup, hot update |
| `config_flow.py` | picks the vacuum; the options flow does the Mi login (captcha, 2FA) |
| `camera.py` | when to download, attributes, serving the image |
| `micloud.py` | legacy Mi cloud client: login state machine, signed RC4 calls. Blocking, no HA imports |
| `map.py` | decrypts and draws the map. Blocking, no HA imports |

Why two logins: Xiaomi Home's OAuth host answers 404 on every file-URL route
([details](research.md#live-test-results)).

## Decisions worth knowing

- **Device**: a device belongs to one config entry since HA 2026.8, so the camera sets
  `device_entry` to Xiaomi Home's device. Don't give it a `device_info` with Xiaomi Home's
  identifier: that creates a duplicate device.
- **Private API**: `hass.data["xiaomi_home"]` is Xiaomi Home's internal state. The client is
  looked up on every use, because reloading Xiaomi Home replaces it.
- **Push, not polling**: Xiaomi Home forwards p10.1 after every map upload. That only marks the
  map as due; one background tick every 2 s does the download and never overlaps itself. The tick
  also subscribes again when a reload of Xiaomi Home replaced its device object.
- **Drawing** happens once per download, in the executor. The PNG is made only when someone views
  the camera and the map changed.
- **Secrets**: never put the password, tokens, a signed URL or the account `uid` in a log,
  attribute or exception text. `_redact` and the `from None` raises are there for that.
- **Untrusted data**: the map file could be hostile. The link must be https, the download and each
  step after it have limits (`MAX_*` in `camera.py` and `map.py`), every number goes through
  `_num`, and only checked furniture fields become an attribute. A value outside the limits is
  skipped, or the map is refused and the last good one stays.
- **Requests that carry secrets** (password login, signed calls) send them in the body, not in the
  URL (URLs get logged), and don't follow redirects. Neither does the map download.

## Hot update

Home Assistant imports an integration once and keeps the modules until it restarts; "Reload"
only runs the old code again. `__init__.py` works around this:

1. At import it notes the mtime and size of its files (`_LOADED`).
2. Every 30 s it compares them with the disk. If they changed, and stayed the same between two
   checks (so the copy has finished), it schedules a reload of the config entry.
3. `async_setup_entry` calls `_load_new_code`, also on a manual Reload:
   - `map` and `micloud` are dropped from `sys.modules`, to be imported afresh;
   - `__init__`, `config_flow` and the platforms are reloaded **in place** with
     `importlib.reload`, because Home Assistant holds references to those module objects.
4. It then calls `async_setup_entry` again, which is now the new one.

After a successful setup it deletes the "restart required" repair that HACS creates for every
update (`issue_domain` is ours, the ID starts with `restart_required`).

If the import fails, setup raises `ConfigEntryNotReady` with a request to restart, and retries
by itself, so a fixed update recovers too.

What this means for changes:

- Don't keep state in module globals: it is lost on update.
- These still need a restart; say so in the release notes: new `requirements` or
  `dependencies` in the manifest, and a config entry `VERSION` bump (Home Assistant runs
  `async_migrate_entry` before our setup, so with the old code).
- With two vacuums each entry reloads by itself, so old and new code can run side by side for
  up to a minute.

## Tests

```sh
# Plain scripts, no Home Assistant
uv run --no-project --with pillow --with cryptography python tests/test_map.py
uv run --no-project --with requests python tests/test_micloud.py
# In a real Home Assistant core, with xiaomi_home and Xiaomi's cloud faked
uv run --no-project --with pytest-homeassistant-custom-component --with PyTurboJPEG \
  python -m pytest --asyncio-mode=auto tests/test_ha.py
# Lint, and Home Assistant's own integration check
uvx ruff check .
docker run --rm -v "$PWD":/github/workspace ghcr.io/home-assistant/hassfest
```

There is no CI on purpose: run these before every push.

The test plugin pins the Home Assistant version it was made for, often a month or two behind.

## Release

1. Raise `version` in `manifest.json`, and `homeassistant` in `hacs.json` if a newer HA API is used.
2. In `CHANGELOG.md`, move "Unreleased" under `## <version> - <date>`.
3. Run all tests and checks, merge to `main`.
4. `git tag -m v1.2.3 v1.2.3 && git push origin v1.2.3`. The tag must match `manifest.json`.
5. On GitHub: *Releases → Draft a new release*, pick the tag, paste the changelog section. HACS
   then offers the update.
