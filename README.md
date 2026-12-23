# <img src="custom_components/xiaomi_x20_map/brand/icon.png" alt="" width="40" align="top"> Xiaomi X20 Pro Map (Home Assistant)

[![Release](https://img.shields.io/github/v/release/adamkoro/xiaomi_x20_pro_map_ha)](https://github.com/adamkoro/xiaomi_x20_pro_map_ha/releases)
[![HACS](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)
[![License](https://img.shields.io/github/license/adamkoro/xiaomi_x20_pro_map_ha)](LICENSE)

> [!WARNING]
> This repo is **under development**. The code and docs were written by
> [Claude](https://claude.com/claude-code) (Anthropic's AI assistant).

A HACS custom integration that adds a **live map camera** for the Xiaomi Robot Vacuum
X20 Pro (`xiaomi.vacuum.d102gl`): rooms, furniture, dock, cleaning path and the robot. It runs
**on top of** the official [Xiaomi Home](https://github.com/XiaoMi/ha_xiaomi_home)
integration and puts the camera on the vacuum's existing device.

<p align="center">
  <img src="docs/images/map.png" width="640"
       alt="Sample map: coloured rooms with names, furniture, the dock, the cleaning path and the robot">
  <br><sub>Sample of a made-up flat, drawn by the integration's own code</sub>
</p>

Xiaomi Home's own login can't hand out the map download link, so that one call uses a second,
legacy Mi-account login that you enter in this integration's options.

- Map, path and robot position refresh about every 10 seconds while cleaning
- Captcha and 2FA handled inside the Configure dialog; the password is not stored
- **Updates load by themselves, without restarting Home Assistant**
- English and Hungarian

Status: the map, dock and robot position work on a real X20 Pro. What is still unknown:
[open questions](docs/research.md#open-questions).

## Install

Needs Home Assistant **2026.8 or newer** (tested on 2026.10.4 and 2026.12.3) with Xiaomi Home
set up.

1. [![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=adamkoro&repository=xiaomi_x20_pro_map_ha&category=integration)
   and download it, or copy `custom_components/xiaomi_x20_map/` into
   `/config/custom_components/`. Restart HA (only for this first install).
2. *Settings → Devices & services → Add integration → Xiaomi X20 Pro Map*, pick the vacuum.
3. On that integration's card, choose **Configure** and log in with your Mi account.

## Updating

Install the update in HACS (or copy the new files). The integration notices within about a
minute, loads the new code and reloads itself. **You don't need to restart Home Assistant**,
and can ignore HACS's "restart required" notice; it disappears within about a minute. The camera's `version` attribute shows what
is really running.

Coming from 0.4.0 or older, the update to 0.5.0 still needs one last restart.
[When a restart is still needed](docs/usage.md#updating)

## Documentation

- [Usage](docs/usage.md): login, what gets stored, camera attributes, troubleshooting
- [Architecture](docs/architecture.md): how it works, hot update, development and tests
- [Research](docs/research.md): protocol findings, test history, open questions
- [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## License

[MIT](LICENSE). Parts are ported from
[xiaomi-vac](https://github.com/letitbe-dull/xiaomi-vac),
[Xiaomi Cloud Map Extractor](https://github.com/PiotrMachowski/Home-Assistant-custom-components-Xiaomi-Cloud-Map-Extractor)
and [Xiaomi-cloud-tokens-extractor](https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor),
see [third-party licenses](custom_components/xiaomi_x20_map/THIRD_PARTY_LICENSES.md).

This is an unofficial project, not affiliated with or endorsed by Xiaomi, Home Assistant or HACS.
Names and trademarks belong to their owners and are used only to say what this works with. Xiaomi
Home is a separate program with [its own license](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LICENSE.md)
(non-commercial use only); this project contains none of its code.
