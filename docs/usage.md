# Usage

## Mi-account login

*Settings → Devices & services → Xiaomi X20 Pro Map → Configure*. Everything happens in the
dialog, no browser detours:

1. Mi account (email, phone or numeric ID) and password.
2. **Captcha** (if Xiaomi asks): type the characters in the image. A wrong code shows a fresh
   image.
3. **Verification code** (if Xiaomi asks for 2FA): Xiaomi e-mails it (SMS if the account has
   no e-mail; that path is unverified).

Solving a captcha or signing in with a browser does not help: Xiaomi ties both to the login
session inside Home Assistant.

### What is stored

The account name and the session (`ssecurity`, `serviceToken`, `passToken`), as plain JSON in
`.storage/core.config_entries`; Home Assistant doesn't encrypt config entries. The password is
**not** stored. The `passToken` is as powerful as the password, so guard `/config` and your
backups. None of these is logged or shown in attributes, and the account `uid` appears as `<uid>`.

An expired session is renewed with the `passToken` and saved. If that fails, the camera stops
trying and its `error` asks you to log in again. It never tries the password by itself, so it
can't lock your account.

## The camera

| | While cleaning or returning | Otherwise |
|---|---|---|
| Robot position | every 4 s | every 5 min |
| Map and path | every 2 min, and right after cleaning | every 10 min |

After a failed map download it waits 10 minutes, and keeps showing the last good map.

### Attributes

| Attribute | Meaning |
|---|---|
| `version` | the version of the code that is running |
| `live` | the vacuum is cleaning or returning |
| `error` | why the last map download failed; missing when all is well |
| `attempts` | every cloud route tried in a failed download |
| `position_error` | why the last position poll failed |
| `robot_position` | `x`, `y` (mm) and `yaw` (degrees), or `unparsed` |
| `robot_position_raw` | the position exactly as the robot sent it |
| `map_obj_name`, `obj_name_used`, `file_url_endpoint` | which cloud file and route the map came from |
| `map_keys`, `map_3d_info` | diagnostics for finding the furniture data |

## Updating

Install the update in HACS, or copy the new files over the old ones. Within about a minute the
integration loads the new code and reloads itself; the camera is unavailable for a moment. To do
it at once: integration card → ⋮ → **Reload**.

Home Assistant and HACS don't know about this:

- HACS still shows "restart required". You can ignore it; it goes away with the next restart.
- The integration page shows the old version until the next restart. Look at the camera's
  `version` attribute instead.
- Before HA 2026.11, new or changed texts in dialogs appear only after a restart.

A restart **is** needed:

- after the first install, and when updating from 0.4.0 or older;
- when the integration card says *"The installed update can't be loaded on the fly"*, for
  example because the new version needs a new Python package;
- when the release notes say so.

## Troubleshooting

| What you see | What to do |
|---|---|
| "Xiaomi Home isn't running yet" | Fix or wait for Xiaomi Home; this one retries by itself. If you removed and re-added Xiaomi Home, do the same with this integration. |
| `error`: "No Mi account set…" | Log in under Configure. |
| `error`: "Mi session expired…" | Log in again under Configure. |
| `error`: "no file URL endpoint worked…" | Look at `attempts`. |
| `error`: "map download failed: …" | A network problem; it retries in 10 minutes. |
| `robot_position` is `unparsed` | Open an issue with the value of `robot_position_raw`. |

Debug log, in `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.xiaomi_x20_map: debug
```
