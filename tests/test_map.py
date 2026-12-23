"""Round-trip check: encrypt a fake map the way the robot does, decrypt + render it.

Run: uv run --with pillow --with cryptography python tests/test_map.py
"""
import base64
import importlib.util
import io
import json
import pathlib
import time
import zlib

from cryptography.hazmat.primitives import padding
from PIL import Image

_p = pathlib.Path(__file__).parents[1] / "custom_components/xiaomi_x20_map/map.py"
_spec = importlib.util.spec_from_file_location("x20map", _p)
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)

MODEL, DID = "xiaomi.vacuum.d102gl", "123456789"

# 4x3 grid: row 0 wall, row 1 floor + room 7, row 2 unknown.
cells = bytes([255, 255, 255, 255, 1, 1, 7, 7, 0, 0, 0, 0])
data = {"width": 4, "height": 3, "resolution": 50,
        "map_data": base64.b64encode(zlib.compress(cells)).decode()}

p = padding.PKCS7(128).padder()
plain = p.update(zlib.compress(json.dumps(data).encode())) + p.finalize()
blob = json.dumps({"version": 2, "data": base64.b64encode(
    m._aes(m.map_key(MODEL, DID), plain, True)).decode()}).encode()

assert m.decrypt(blob, MODEL, DID) == data
img = Image.open(io.BytesIO(m.MapImage(data, scale=1).png()))
assert img.size == (4, 2), img.size  # unknown row cropped
# Flipped: top row is room/floor, bottom row is wall.
assert img.getpixel((3, 0))[:3] == m._ROOM_COLORS[7 % 6] and img.getpixel((0, 1))[:3] == (0x33,) * 3
assert img.getpixel((0, 0))[:3] == (0xcc,) * 3

# Dock + robot: 20x20 floor at 50 mm/cell, origin (-500, -500) mm. Headings are milliradians.
floor = bytes([1]) * 400
big = {"width": 20, "height": 20, "resolution": 50, "origin_x": -500, "origin_y": -500,
       "map_data": base64.b64encode(zlib.compress(floor)).decode(),
       "have_pile": True, "pile_x": 0, "pile_y": -400, "pile_yaw": 0}


def render(**extra):
    return Image.open(io.BytesIO(m.MapImage({**big, **extra}, scale=1).png()))


mi = m.MapImage(big, scale=1)
assert mi.to_px(-500, -500) == (0, 20)  # origin = bottom-left after the flip
assert mi.to_px(0, 0) == (10, 10)
assert mi.dock == (0.0, -400.0, 0.0) and mi.robot is None
assert m.MapImage({**big, "pile_x": None}).dock is None  # incomplete dock data must not kill the map
im = render(paths={"points": [{"x": -400, "y": 300}, {"x": 400, "y": 300}]})
assert im.getpixel((10, 4)) == (255, 255, 255, 255)  # path: solid white
im = render()
assert im.getpixel((8, 18))[:3] == m.DOCK_COLOR  # pile (0, -400) mm -> near the bottom (centre = heading tick)
assert im.getpixel((10, 5))[:3] == (0xcc,) * 3
im = render(position={"x": 0, "y": 250, "yaw": 1571})
assert im.getpixel((8, 5))[:3] == m.ROBOT_COLOR  # (0, 250) mm -> 5 rows from the top
assert im.getpixel((10, 1))[:3] == (255, 255, 255)  # heading 90 deg = north = up

# The real robot's docked heading: 7853 mrad = 450 deg = straight out of the dock.
assert m.pose({"x": -10, "y": -159, "yaw": 7853}) == (-10, -159, 90)
assert m.pose({"x": 1, "y": 2, "yaw": -1571}) == (1, 2, 270)
assert m.pose({"x": 1, "y": 2}) == (1, 2, None) and m.pose({"x": 1, "y": 2, "yaw": "?"}) == (1, 2, None)
assert m.pose(None) is None and m.pose({"x": "?"}) is None and m.pose("") is None

# Furniture: outlined; an entry in an unknown shape is skipped, not fatal.
sofa = {"id": 1, "type": 1110, "pos": [-300, 0, 300, 0, 300, 300, -300, 300], "update": 0}
im = render(furniture=[{"pos": None}, {"pos": [1, 2]}, {"pos": ["a"] * 8}, 5, sofa])
assert im.getpixel((10, 10)) == m.FURNITURE_COLOR  # edge
assert im.getpixel((10, 7)) != im.getpixel((2, 7)) == (0xcc, 0xcc, 0xcc, 0xff)  # filled, floor beside it
render(furniture={"odd": 1})
# The owner's real bed (corners from the top left, by the bottom): pillows at the top end.
bed = {"id": 2, "type": 1110, "pos": [-400, 400, -400, -400, 400, -400, 400, 400], "update": 1}
im = Image.open(io.BytesIO(m.MapImage({**big, "have_pile": False, "furniture": [bed]}).png()))
assert im.getpixel((28, 20)) == im.getpixel((52, 20)) == m.PILLOW_COLOR != im.getpixel((28, 60))

# Room names: accents dropped, kept inside the picture, odd entries skipped.
plain = m.MapImage(big).png()
room = {"room_name": "Háló", "name_pos_x": 480, "name_pos_y": 0}
named = m.MapImage({**big, "room_attrs": [room]}).png()
assert named != plain and named == m.MapImage({**big, "room_attrs": [{**room, "room_name": "Halo"}]}).png()
assert m.MapImage({**big, "room_attrs": [{"room_name": "x"}, 5, {**room, "room_name": ""}]}).png() == plain

# p10.1: plain when idle, JSON with the upload time while cleaning.
assert m.object_name("1/2/0") == "1/2/0" == m.object_name('{"index":1798033997,"obj_name":"1/2/0"}')
assert m.object_name("") is None and m.object_name(None) is None and m.object_name("{broken") is None
assert m.object_name('{"index":1}') is None

try:
    m.decrypt(blob, MODEL, "999")
    raise AssertionError("wrong did must not decrypt")
except (ValueError, zlib.error):
    pass
# Size limits: a zip bomb or absurd grid is refused, not inflated.
try:
    m._inflate(zlib.compress(b"\0" * 2000), 1000)
    raise AssertionError("over-limit inflate must fail")
except ValueError:
    pass
assert m._inflate(zlib.compress(b"ok"), 1000) == b"ok"
try:
    m.MapImage({**big, "width": 10**6, "height": 10**6})
    raise AssertionError("huge map must be refused")
except ValueError:
    pass
# Hostile values: refused or skipped, and quickly (some of these froze all of Home Assistant).
start = time.monotonic()
grid = base64.b64encode(zlib.compress(b"\1" * 2048 * 2048)).decode()
for bad in ({"resolution": 0.001}, {"resolution": float("nan")}, {"resolution": -50},
            {"width": 2048, "height": 2048, "map_data": grid}, {"origin_x": float("inf")}):
    try:
        m.MapImage({**big, "position": {"x": 0, "y": 0}, **bad})
        raise AssertionError(f"{str(bad)[:60]} must be refused")
    except ValueError:
        pass
nan, inf = float("nan"), float("inf")
assert m.pose({"x": nan, "y": 0}) is None and m.pose({"x": 1, "y": 2, "yaw": inf}) == (1, 2, None)
assert m.pose({"x": 2**2000, "y": 0}) is None
odd = [{"x": None, "y": 1}, {"x": nan, "y": 1}, {"x": 1e300, "y": 1}, 5]
line = [{"x": -400, "y": 300}, {"x": 400, "y": 300}]
assert m.MapImage({**big, "paths": {"points": odd + line}}).png() == m.MapImage({**big, "paths": line}).png()
m.MapImage({**big, "paths": line * 500_000, "room_attrs": [room] * 100_000, "furniture": [bed] * 100_000})
assert m.MapImage({**big, "room_attrs": [{**room, "name_pos_y": 1e300}, {**room, "name_pos_x": nan}]}).png() == plain
assert m.MapImage({**big, "room_attrs": [{**room, "room_name": "a\nb"}]}).png() != plain
# Only checked fields leave the map file: these end up in a Home Assistant attribute.
assert m.MapImage({**big, "furniture": [2**70, "\ud800", {**bed, "pos": [2**31] * 8}, {**bed, "type": "\ud800"},
                                        {**bed, "x": 2**70}]}).furniture == [{"type": 1110, "pos": bed["pos"]}]
assert m.MapImage({**big, "furniture": {"odd": 1}}).furniture == []
assert time.monotonic() - start < 10, "too slow"
print("ok")
