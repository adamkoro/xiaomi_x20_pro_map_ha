# Changelog

Versions follow [Semantic Versioning](https://semver.org). A release that needs a Home Assistant
restart says so.

## Unreleased

## 0.7.1 - 2026-12-23

Security and license review.

- A damaged or hostile map file can no longer freeze Home Assistant, fill its memory or break its
  state list: the download, the map and every value in it have limits.
- Requests with Mi session secrets keep them out of the URL, which can end up in logs, and don't
  follow redirects. Session cookies are sent, and map links accepted, only with https.
- Links and the account ID of a shared home no longer reach attributes or the log, and Xiaomi's
  error text can't put a link or image in the login dialog.
- Fixed: one odd value in the map file (such as a path point without coordinates) lost the whole map.
- Fixed: a session renewal could overwrite a login made at the same moment, or report success
  without a new session.
- The `furniture` attribute has only `type` and `pos`.
- The license notices are installed with the integration, and Xiaomi-cloud-tokens-extractor is
  credited.

## 0.7.0 - 2026-12-23

- Furniture is drawn as solid shapes, a bed with pillows.
- Room names on the map (without accents: the built-in font has none).
- Twice the resolution, so the map stays sharp when enlarged.
- The "restart required" repair that HACS creates after every update disappears by itself once the
  new version runs.

## 0.6.0 - 2026-12-23

- The map, path and robot update as soon as the robot uploads a new map, about every 10 seconds
  while it cleans. There is no polling any more, and only one download an hour while it stands in the dock.
- Fixed: the robot and the dock pointed in the wrong direction.
- Fixed: every download while cleaning began with a request that could only fail.
- New: furniture outlines and the `furniture` attribute.
- Removed attributes: `robot_position_raw` and `map_3d_info` (always empty on this robot),
  `position_error`, `map_keys`.

## 0.5.1 - 2026-12-23

- The integration has its own icon.
- MIT license.

## 0.5.0 - 2026-12-23

**Needs one last Home Assistant restart when updating from 0.4.0 or older.**

- Updates load by themselves, without restarting Home Assistant.
- The camera's `version` attribute shows the version that is running.

## 0.4.0 - 2026-12-23

**Needs Home Assistant 2026.8 or newer.**

- Works with the device model of current Home Assistant; the duplicate device is removed.
- Hungarian translation.
- The Mi password is no longer stored, and signed links and the account ID no longer reach logs
  or attributes.
- An expired Mi session is renewed at once instead of 10 minutes later, and saved.
- Setup waits for Xiaomi Home instead of failing.
- The image is served as PNG, and drawn only when someone views it.
- Fixed: one odd cloud answer, a download timeout or missing dock data could stop the map.

## 0.3.0 to 0.3.3 - 2026-11-15

- Dock, cleaning path and live robot position on the map.

## 0.2.0 and 0.2.1 - 2026-11-14

- Mi-account login with captcha and 2FA; the map renders for the first time.

## 0.1.0 and 0.1.1 - 2026-11-14

- First version.
