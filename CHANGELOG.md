# Changelog

Versions follow [Semantic Versioning](https://semver.org). A release that needs a Home Assistant
restart says so.

## Unreleased

## 0.5.1 - 2026-12-23

- The integration has its own icon.
- MIT license, automatic checks and releases.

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
