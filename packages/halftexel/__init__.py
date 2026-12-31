# SPDX-License-Identifier: GPL-3.0-or-later
"""HalfTexel — Pixel-snapped trim-sheet UVs, PSX materials, preflight, and clean export."""

from . import export_core, material_psx, preflight, props, trim_painter, ui, uv_trim

_MODULES = (
    props,
    uv_trim,
    trim_painter,
    material_psx,
    preflight,
    export_core,
    ui,
)


def register():
    for mod in _MODULES:
        mod.register()


def unregister():
    for mod in reversed(_MODULES):
        mod.unregister()
