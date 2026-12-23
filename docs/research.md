# Research and history

How the map was found, what was tried on the real robot, and what is still unknown.
For how the code works today, see [architecture.md](architecture.md).

## Open questions

1. What do the furniture `type` codes mean (bed, sofa, …), and is `pos` really a list of corner
   points? The camera's `furniture` attribute shows the raw list. The one other project that
   mentions it ([xiaomi-vacuum-ov51gl](https://github.com/jrrome/xiaomi-vacuum-ov51gl/blob/main/docs/map.md))
   has `{"type": 1110, "pos": [x1, y1, …]}`, without a list of codes.

Answered:

- xiaomi_home's OAuth host has no file-URL route at all (404 on every one), hence the legacy
  Mi-account login.
- The legacy route that works for d102gl is `/v2/home/get_interim_file_url_pro`.
- p10.1 holds `<uid>/<did>/0`, the cloud object name.
- The map blob is the "version 2" JSON format.
- p10.4 `vacuum-position` is always an empty string on d102gl, also while cleaning, and is never
  pushed. The robot's position is `position` in the map file.
- Headings (`position.yaw`, `pile_yaw`) are milliradians, counter-clockwise from +x.
- The robot uploads a map about every 10 s while cleaning and returning, then a few more while the
  base station works. Standing in the dock it uploads nothing.
- The furniture is in the map file: `furniture`, a list of `{id, pos, type, update}`. p10.9
  `map-3d-info` is always empty.

Details: [v0.6.0](#v060-measured-on-the-real-robot).

Ideas for later: room names (`room_attrs[].room_name` with `name_pos_x/y` in the map file).

## Research findings (2026-11-14)

### 1. MIoT spec for d102gl

`urn:miot-spec-v2:device:vacuum:0000A006:xiaomi-d102gl:1` (from
`miot-spec.org/miot-spec-v2/instance?type=…`) has a **`vacuum-map` service, siid 10**:

| iid | name | access | use |
|---|---|---|---|
| p10.1 | `map-obj-name` | read, notify | cloud object name of the current map blob |
| p10.2 | `trajectory-obj-name` | read, notify | cloud object name of the cleaning path |
| p10.3 | `clean-record` | read, notify | |
| p10.4 | `vacuum-position` | read, notify | robot position (always empty on d102gl) |
| p10.5 | `map-management` | read, notify | |
| p10.6 | `current-map-id` | read, notify | |
| p10.7 | `carpet-obj-name` | read, notify | carpet layer object |
| p10.9 | `map-3d-info` | read, notify | |
| p10.13 | `backup-map-list` | read, notify | |
| a10.1–a10.8 | clear / delete / set / save / auto-room-partition / set-name / **update-properties-data** / restore map | | |

Also siid 20 (`custom`): `a20.1 get-history-obj`, `a20.3 set-stop-upload-map`,
`p20.3 updata-difference`. And `p2.16 room-information` (rooms; already in HA).

There is **no "give me the map image" property**. Like every newer Xiaomi robot, the
robot uploads the map to Xiaomi's cloud file store (FDS) and publishes the object
name; the app mints a short-lived download URL for it.

### 2. Cloud file URL endpoint

All reference projects use the same call:

```
POST https://<region>.api.io.mi.com/app/v2/home/get_interim_file_url   (or …_pro)
     data={"obj_name": "<obj name>"}
→ {"result": {"url": "https://…signed FDS URL…"}}
```

Object name: `xiaomi-vac` and the Cloud Map Extractor guess `"<uid>/<did>/0"` (and
slot `1`); Dreame models read it from a property instead. On d102gl, `p10.1
map-obj-name` is the obvious source. Those projects call it through the **legacy Mi
account API** (serviceToken + ssecurity, RC4-signed).

### 3. How xiaomi-vac does it (letitbe-dull/xiaomi-vac, commit of 2026-10-28)

The current xiaomi-vac **lists `xiaomi.vacuum.d102gl`**
(SUPPORTED-MODELS.md; its README says zone cleaning was tested on a d102gl). For maps it
puts d102gl in the "xiaomi JSON-map" family (`map_parsers.py`,
`_XIAOMI_JSON_MAP_PROFILES`) "on spec-family grounds only"; the same family is
hardware-confirmed on d109gl and ov42gl. d106gl, by contrast, uses the ijai protobuf
path, so it is the wrong reference for d102gl.

Pipeline for this family:

1. `get_interim_file_url` with `obj_name = "<uid>/<did>/<slot>"` → signed URL.
2. Download → `{"version": 2, "data": "<base64>"}`.
3. Decrypt (`xiaomi_json_decrypt.py`, reverse-engineered from the app's RN plugin):
   `mk = model[-16:]`, `key = md5(AES-CBC(mk, IV="ABCDEF1234123412", pkcs7(mk + did)))`,
   then AES-CBC(key, same IV) → unpad → zlib → JSON.
   Only model and did are needed, no MAC or Wi-Fi SN.
4. JSON: `width`, `height`, `resolution` (mm/px), `origin_x/y` (mm), `pile_x/y` (dock,
   mm), `map_room_info`, and `map_data` = base64+zlib, **one byte per cell**, row 0 =
   origin_y. Cells: 0 unknown, 1–2 floor, 3–63 room grid id, >63 wall.

`custom_components/xiaomi_x20_map/map.py` is a port of steps 3–4 that uses only
`cryptography` + Pillow (both already in HA core), so the integration has no extra
requirements.

### 4. xiaomi_home internals we reuse

- `hass.data["xiaomi_home"]["miot_clients"][entry_id]` → `MIoTClient`.
- `client.device_list[did]` → `{did, uid, name, model, urn, …}`.
- `client.cloud_server` → `"de"`. `client.miot_http` → `MIoTHttpClient`: host
  `de.ha.api.io.mi.com`, header `Authorization: Bearer<token>`, `X-Client-BizId: haapi`,
  OAuth app id `2882303761520251711`. xiaomi_home refreshes the token itself.
- `miot_http.get_prop_async(did, 10, 1)` reads `map-obj-name` (public API).
- `miot_http._MIoTHttpClient__mihome_api_post_async(url_path, data)` sends any
  `/app/v2/...` call with that token (private, name-mangled; it may break when
  xiaomi_home updates).
- Device identifier `("xiaomi_home", f"{cloud_server}_{did}")`, so our camera
  attaches to the existing device.

### 5. Other references

- **Tasshack/dreame-vacuum**: d102gl unsupported (it is not a Dreame-protocol device).
  Useful only for the general `get_interim_file_url` + property object-name pattern.
- **Xiaomi Cloud Map Extractor**: legacy-login only, fails on new `xiaomi.vacuum.*`.
  Its `vacuum-map-parser-xiaomi` decrypt is broken for 20-char model names (see the
  xiaomi-vac notes).

## Live test results

### 2026-11-14, v0.1.0: `get_interim_file_url` is 404 on the HA OAuth host

- Reading `p10.1 map-obj-name` through xiaomi_home works: it returns `<uid>/<did>/0`,
  exactly the name xiaomi-vac guesses (so slot 0 is the current map).
- `POST https://de.ha.api.io.mi.com/app/v2/home/get_interim_file_url` with xiaomi_home's
  Bearer token returns **HTTP 404** for both `/0` and `/1`. A 404 is a "no such route"
  answer, not an auth or body error: the HA OAuth gateway doesn't expose this API
  (or not under this path).

### v0.1.1: probing other routes

The camera now sends the request itself (same host and headers as xiaomi_home) and
tries each route below with two body shapes (`{"obj_name": …}` and the legacy
`{"data": "{\"obj_name\": …}"}`), stopping at the first that returns a `url`.
A route that gives 404 is skipped for the other bodies and names.

| Route | Seen in |
|---|---|
| `/app/v2/home/get_interim_file_url` | xiaomi-vac, Cloud Map Extractor (v2 models) |
| `/app/v2/home/get_interim_file_url_pro` | xiaomi-vac (ijai), dreame-vacuum |
| `/app/home/getmapfileurl` | Cloud Map Extractor (Roborock) |
| `/app/home/getfileurl`, `/app/home/getfileurl_v3` | dreame-vacuum |

Every attempt (route, body, name, HTTP status, first 200 chars of the reply) is
listed in the camera's `attempts` attribute; the working one is shown in
`file_url_endpoint`. After a full failure it waits 10 minutes before probing again.

### 2026-11-14, v0.1.1: no file-URL route on the OAuth host

All five routes above returned **404** on `de.ha.api.io.mi.com`. The HA OAuth gateway
simply doesn't expose file URLs. Decision (user approved): an optional legacy
Mi-account login only for this call.

### v0.2.0: legacy Mi-account API for the file URL

- `micloud.py`: password login via `account.xiaomi.com/pass/serviceLogin` +
  `serviceLoginAuth2` (sid `xiaomiio`) → `ssecurity`, `serviceToken`; signed RC4
  requests to `https://<region>.api.io.mi.com/app<path>` with `data={"obj_name": …}`.
  Ported from Cloud Map Extractor / xiaomi-vac; RC4 in plain Python, no new requirements.
- Region comes from xiaomi_home (`de`). Routes tried in order:
  `/v2/home/get_interim_file_url` (xiaomi-vac's choice for d102gl's family),
  `/v2/home/get_interim_file_url_pro`, `/home/getmapfileurl`.
- Camera attributes: `attempts` (route, name, HTTP status, Xiaomi's code/message;
  never a returned URL), `file_url_endpoint` (region + route that worked),
  `error`, `map_obj_name`, `obj_name_used`.

### 2026-11-14, v0.2.0: captcha can't be solved in a browser

Xiaomi answered the login with a captcha (`code 87001`, a `/pass/getCode` URL). Opening
that URL in a browser only downloads the image (a JPEG with no extension), and a
browser sign-in doesn't help either: the captcha belongs to HA's own login session.

### v0.2.1: captcha and 2FA inside the options flow

- `micloud.py` is a state machine (`begin_login` / `submit_captcha` / `submit_2fa` →
  `ok` | `captcha` | `2fa`). The options flow keeps one `MiCloud` (one
  `requests.Session`) across its steps.
- Captcha: fetched with that session, shown as a `data:` URI image in the step
  description, `captCode` sent back to `serviceLoginAuth2`. 87001 again = wrong code,
  new image.
- 2FA: `identity/auth/sendEmailTicket` (then `sendPhoneTicket`), code step,
  `verifyEmail`/`verifyPhone`, then the finish redirects to the STS link
  (ported from xiaomi-vac).
- The session is saved in the entry; the camera renews it with the `passToken`.

### 2026-11-15, v0.2.1: the map renders

The captcha step worked, and the map now renders on HA. Working route:
`file_url_endpoint = "de /v2/home/get_interim_file_url_pro"` (not the plain
`get_interim_file_url` xiaomi-vac assumed for this family). The blob is the version-2
JSON format.

### v0.3.0: dock, live robot, cleaning path

- **Dock**: `have_pile` + `pile_x/pile_y` (mm) from the map JSON, heading tick from
  `pile_yaw`; same transform as the rooms:
  `col = (x − origin_x) / resolution`, `row = height − (y − origin_y) / resolution`
  (north up), minus the crop, times the scale.
- **Cleaning path**: `paths.points[]` (`{x, y}` mm) from the same map JSON, drawn
  into the base image. That's the path as of the last map upload; the separate
  `p10.2 trajectory-obj-name` object is not used yet.
- **Robot**: `p10.4 vacuum-position`, read with xiaomi_home's cloud client (one
  `prop/get` for p10.1 + p10.4) and also through xiaomi_home's property push
  (`MIoTDevice.sub_property`, which keeps xiaomi_home's own handler). The d102gl format is
  unknown, so `parse_position` accepts JSON/dict `{x, y, yaw|phi|angle|…}` (also nested
  under `position`/`pos`), Dreame-style `{robotPos: [x, y], robotPhi}`, a list
  `[x, y(, a)]` or `"x,y(,a)"` text, in map millimetres. Angles: radians, centi-degrees
  or degrees (the vacuum_map_parser_xiaomi heuristic, but kept to 0–360 so the heading
  keeps its direction). If p10.4 can't be read, the robot pose saved in the map file
  (`position`) is drawn instead.
- **Live** (background tick every 2 s, cheap when nothing is due):
  - p10.1 + p10.4 every **4 s** while xiaomi_home's vacuum entity is `cleaning` or
    `returning`, every **5 min** otherwise.
  - Map file: re-downloaded when p10.1 changes, right after a clean finishes, every
    **2 min** while cleaning (so the path grows) and every **10 min** otherwise.
  - Each position change only stamps the robot onto the cached base image (PNG at
    `compress_level=1`). `async_camera_image` just returns the last frame, and
    `frame_interval = 2 s` for the MJPEG "live" camera view.
- New attributes: `robot_position_raw` (the p10.4 value as received),
  `robot_position` (`{x, y, yaw}` or `"unparsed"`), `live`, `position_error`.
  `robot_position*` and `attempts` are kept out of the recorder.

### v0.4.0: current Home Assistant, fixes

- **HA 2026.8+ device model**: a device belongs to one config entry, so the camera links
  to Xiaomi Home's device with `device_entry` (not a copied identifier). The duplicate
  device older versions got is removed at start; the camera entity stays. Replaces the
  deprecated `async_get_device`; the options flow is an `OptionsFlowWithReload`.
- Setup retries while Xiaomi Home isn't running (was: `KeyError`).
- An expired Mi session is renewed and the request repeated at once (was: no map update
  for 10 minutes), and the renewed session is saved in the config entry.
- Hungarian translation (`translations/hu.json`), including the camera's name.
- The image is served as `image/png` (was labelled JPEG).
- Decrypting runs outside the event loop, the first download no longer holds up HA's
  startup, and the PNG is drawn only when someone views it and something changed.

### v0.5.0: updates without a restart

The integration imports its own new files after an update, see
[architecture.md](architecture.md#hot-update).

### v0.6.0: measured on the real robot

2026-12-23, from the camera's attributes and the recorder history of Xiaomi Home's own sensors
(3 days, several cleans):

- **p10.4** (`vacuum-position`): only `""`, in every state. Read from Xiaomi's cloud cache
  (`datasource: 1`, the only one Xiaomi Home offers); asking the robot directly
  (`datasource: 2`) was not tried.
- **p10.1** (`map-obj-name`): plain `<uid>/<did>/0` when idle. While cleaning, Xiaomi Home gets
  `{"index": 1798033997, "obj_name": "<uid>/<did>/0"}` pushed every ~10 s; `index` is the upload
  time. Up to 0.5.1 the camera used that whole JSON text as the object name, so the first request
  of each download failed and the guessed name saved it.
- **Uploads while docked**: some in the minutes after a clean (dust, mop washing), then none for
  hours, apart from a rare single one.
- **Heading**: `pile_yaw` is 7853 = 2.5 π × 1000, so milliradians: 90°, straight out of the dock.
  Read as centi-degrees (up to 0.5.1) it gave 78.5°, and that is how the docked robot was drawn too.
  [ha-xiaomi-live-map](https://github.com/ArnavVarshney/ha-xiaomi-live-map) and
  [RabiRoute](https://github.com/vb2250158/RabiRoute) found the same unit on other models.
- **Map JSON keys**: `map_id, map_type, width, height, resolution, origin_x/y, have_pile,
  pile_x/y/yaw, task_id, map_name, map_room_info, room_attrs, furniture, map_3d_info` (wall lines
  per room)`, position, current_cleaning_config, paths`.
