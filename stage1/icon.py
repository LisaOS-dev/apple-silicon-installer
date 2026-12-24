#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The picture beside Lisa's name in the Mac's startup list, from mark.svg:
    python3 stage1/icon.py logo.icns      (needs cairo and librsvg)"""
import io, math, pathlib, struct, sys
import cairo, gi
gi.require_version("Rsvg", "2.0")
from gi.repository import Rsvg

KINDS = ((b"ic07", 128), (b"ic08", 256), (b"ic09", 512), (b"ic10", 1024))


def picture(size):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size); c = cairo.Context(surface)
    a, b, r = size * 0.0977, size * 0.9023, size * 0.18
    for x, y, t in ((b - r, a + r, -90), (b - r, b - r, 0), (a + r, b - r, 90), (a + r, a + r, 180)):
        c.arc(x, y, r, math.radians(t), math.radians(t + 90))
    c.close_path(); c.set_source_rgb(0.07, 0.07, 0.08); c.fill()
    mark = Rsvg.Handle.new_from_file(str(pathlib.Path(__file__).parent / "mark.svg"))
    box = Rsvg.Rectangle(); box.width = size * 0.56; box.height = box.width * 7 / 24
    box.x, box.y = (size - box.width) / 2, (size - box.height) / 2
    mark.render_document(c, box)
    out = io.BytesIO(); surface.write_to_png(out)
    return out.getvalue()


body = b"".join(kind + struct.pack(">I", len(png) + 8) + png for kind, png in ((k, picture(s)) for k, s in KINDS))
pathlib.Path(sys.argv[1]).write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)
