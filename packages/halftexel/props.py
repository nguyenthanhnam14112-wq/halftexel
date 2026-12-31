# SPDX-License-Identifier: GPL-3.0-or-later
"""Property definitions for HalfTexel Core."""

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    StringProperty,
)


_SYNCING_BLEED = False


def _on_bleed_guard_update(self, _context):
    global _SYNCING_BLEED
    if _SYNCING_BLEED:
        return
    _SYNCING_BLEED = True
    try:
        if self.uv_bleed_guard == 'NEAREST_EPS':
            self.half_texel_inset = True
            self.inset_px = 0.02
        elif self.uv_bleed_guard == 'HALF_TEXEL':
            self.half_texel_inset = True
            self.inset_px = 0.5
        elif self.uv_bleed_guard == 'NONE':
            self.half_texel_inset = False
            self.inset_px = 0.0
        elif self.uv_bleed_guard == 'CUSTOM':
            self.half_texel_inset = True
    finally:
        _SYNCING_BLEED = False


def _on_legacy_half_texel_update(self, _context):
    global _SYNCING_BLEED
    if _SYNCING_BLEED:
        return
    _SYNCING_BLEED = True
    try:
        if not self.half_texel_inset:
            self.uv_bleed_guard = 'NONE'
        elif self.uv_bleed_guard == 'NONE':
            if abs(self.inset_px - 0.5) < 1e-4:
                self.uv_bleed_guard = 'HALF_TEXEL'
            elif abs(self.inset_px - 0.02) < 1e-4:
                self.uv_bleed_guard = 'NEAREST_EPS'
            else:
                self.uv_bleed_guard = 'CUSTOM'
    finally:
        _SYNCING_BLEED = False


def _on_legacy_inset_px_update(self, _context):
    global _SYNCING_BLEED
    if _SYNCING_BLEED:
        return
    _SYNCING_BLEED = True
    try:
        val = float(self.inset_px)
        if self.uv_bleed_guard != 'CUSTOM':
            if val <= 1e-6:
                self.uv_bleed_guard = 'NONE'
                self.half_texel_inset = False
            elif abs(val - 0.02) < 1e-4:
                self.uv_bleed_guard = 'NEAREST_EPS'
                self.half_texel_inset = True
            elif abs(val - 0.5) < 1e-4:
                self.uv_bleed_guard = 'HALF_TEXEL'
                self.half_texel_inset = True
            else:
                self.uv_bleed_guard = 'CUSTOM'
                self.half_texel_inset = True
        else:
            self.half_texel_inset = val > 1e-6
    finally:
        _SYNCING_BLEED = False


class HTX_CoreSettings(bpy.types.PropertyGroup):
    # --- Trim-Sheet UV Settings ---
    uv_region_mode: EnumProperty(
        name="Region Mode",
        description="Define target trim region by grid cells or exact pixel coordinates",
        items=[
            ('GRID', "Grid Cell", "Map faces into a cell on a uniform trim grid"),
            ('PIXEL', "Pixel Rect", "Map faces into an exact pixel rectangle (X, Y, W, H)"),
        ],
        default='GRID',
    )
    uv_fit_mode: EnumProperty(
        name="Projection",
        description="How each face is fitted into the target trim region",
        items=[
            ('FIT', "Fit Face", "Fit each face cleanly into the trim cell bounds"),
            ('STRIP_REPEAT', "Strip Repeat", "Lock world Px/Meter along repeating strip axis while fitting strip thickness"),
            ('TEXEL_DENSITY', "Texel Density", "Scale both UV axes by pixels-per-meter from the cell origin"),
        ],
        default='FIT',
    )
    tex_width: IntProperty(
        name="Fallback Width",
        description="Texture width in pixels used when no image is bound to the active material",
        default=256,
        min=8,
        max=4096,
    )
    tex_height: IntProperty(
        name="Fallback Height",
        description="Texture height in pixels used when no image is bound to the active material",
        default=256,
        min=8,
        max=4096,
    )
    grid_cols: IntProperty(
        name="Columns",
        description="Number of trim columns across the texture width",
        default=4,
        min=1,
        max=64,
    )
    grid_rows: IntProperty(
        name="Rows",
        description="Number of trim rows down the texture height",
        default=4,
        min=1,
        max=64,
    )
    cell_col: IntProperty(
        name="Col",
        description="Zero-based target column from left",
        default=0,
        min=0,
        max=63,
    )
    cell_row: IntProperty(
        name="Row",
        description="Zero-based target row from top",
        default=0,
        min=0,
        max=63,
    )
    cell_span_x: IntProperty(
        name="Span X",
        description="How many columns the trim region spans",
        default=1,
        min=1,
        max=64,
    )
    cell_span_y: IntProperty(
        name="Span Y",
        description="How many rows the trim region spans",
        default=1,
        min=1,
        max=64,
    )
    px_x: IntProperty(
        name="X (px)",
        description="Left edge of target pixel rectangle (from top-left)",
        default=0,
        min=0,
        max=4095,
    )
    px_y: IntProperty(
        name="Y (px)",
        description="Top edge of target pixel rectangle (from top-left)",
        default=0,
        min=0,
        max=4095,
    )
    px_w: IntProperty(
        name="W (px)",
        description="Width of target pixel rectangle in pixels",
        default=64,
        min=1,
        max=4096,
    )
    px_h: IntProperty(
        name="H (px)",
        description="Height of target pixel rectangle in pixels",
        default=64,
        min=1,
        max=4096,
    )
    pixels_per_meter: FloatProperty(
        name="Px / Meter",
        description="Target texel density when Projection is set to Texel Density",
        default=64.0,
        min=1.0,
        max=2048.0,
    )
    uv_rotate: EnumProperty(
        name="Rotate",
        description="Clockwise rotation in 90-degree increments",
        items=[
            ('0', "0°", "No rotation"),
            ('90', "90°", "Rotate 90 degrees"),
            ('180', "180°", "Rotate 180 degrees"),
            ('270', "270°", "Rotate 270 degrees"),
        ],
        default='0',
    )
    uv_flip_u: BoolProperty(
        name="Flip U",
        description="Mirror mapped UVs horizontally",
        default=False,
    )
    uv_flip_v: BoolProperty(
        name="Flip V",
        description="Mirror mapped UVs vertically",
        default=False,
    )
    uv_scale_u: FloatProperty(
        name="Scale U",
        description="Horizontal UV scale multiplier inside the region",
        default=1.0,
        min=0.05,
        max=16.0,
    )
    uv_scale_v: FloatProperty(
        name="Scale V",
        description="Vertical UV scale multiplier inside the region",
        default=1.0,
        min=0.05,
        max=16.0,
    )
    uv_bleed_guard: EnumProperty(
        name="Bleed Guard",
        description="UV border inset to stop neighbor-tile seam bleeding without slicing PSX pixel borders",
        items=[
            ('NEAREST_EPS', "PSX Nearest (0.02 px)", "Tiny 0.02px float guard preserves full 1px borders on Closest/Point textures"),
            ('HALF_TEXEL', "Half-Texel (0.5 px)", "Inset 0.5px onto texel centers for bilinear or mipmapped engines"),
            ('NONE', "None (0.0 px)", "Exact raw cell edges with zero inset"),
            ('CUSTOM', "Custom (px)", "Use custom pixel inset distance"),
        ],
        default='NEAREST_EPS',
        update=_on_bleed_guard_update,
    )
    half_texel_inset: BoolProperty(
        name="Bleed Guard Enabled",
        description="Legacy toggle synced with Bleed Guard mode",
        default=True,
        update=_on_legacy_half_texel_update,
    )
    inset_px: FloatProperty(
        name="Inset (px)",
        description="Inset distance in texels (0.02px for PSX Nearest, 0.5px for Bilinear/Mipmap)",
        default=0.02,
        min=0.0,
        max=4.0,
        step=2,
        precision=2,
        update=_on_legacy_inset_px_update,
    )
    snap_to_texel_center: BoolProperty(
        name="Texel Center Snap",
        description="Snap UV vertices to pixel centers (+0.5 px) instead of pixel corners",
        default=True,
    )
    painter_overlay_size: IntProperty(
        name="Overlay Size",
        description="Base size (px, DPI-scaled) of the floating 3D Viewport Trim-Sheet Painter overlay",
        default=240,
        min=140,
        max=480,
    )

    # --- Material Settings ---
    mat_name: StringProperty(
        name="Material Name",
        description="Name for the PSX material to create or update",
        default="PSX_Trim_Mat",
    )
    vcol_name: StringProperty(
        name="Vertex Color",
        description="Color attribute name multiplied with the base texture at Factor 1.0",
        default="Col",
    )
    use_backface_culling: BoolProperty(
        name="Backface Culling",
        description="Enable single-sided backface culling (omits doubleSided in glTF)",
        default=True,
    )
    use_alpha_clip: BoolProperty(
        name="Alpha Cutout",
        description="Wire texture alpha through a crisp 0.5 threshold for foliage and grates",
        default=False,
    )
    wire_vertex_color: BoolProperty(
        name="Multiply Vertex Color",
        description="Multiply vertex color attribute into Base Color with Factor locked at 1.0",
        default=True,
    )

    # --- Preflight & Pivot Settings ---
    pivot_mode: EnumProperty(
        name="Pivot Target",
        description="Target origin placement for selected mesh objects",
        items=[
            ('BOTTOM_CENTER', "Bottom Center", "Place origin at XY center and lowest Z"),
            ('CENTER', "Bounds Center", "Place origin at 3D bounding-box center"),
            ('WORLD_ORIGIN', "World Origin", "Bake transforms to world origin (0, 0, 0)"),
        ],
        default='BOTTOM_CENTER',
    )
    pivot_move_to_origin: BoolProperty(
        name="Zero World Location",
        description="After shifting pivot, move object location to (0, 0, 0)",
        default=False,
    )
    tri_budget: IntProperty(
        name="Tri Budget",
        description="Advisory PSX triangle count budget reported by preflight checks",
        default=1000,
        min=10,
        max=500000,
    )
    last_preflight_summary: StringProperty(
        name="Preflight Summary",
        default="Run Check to inspect selected meshes.",
    )

    # --- Single Export Settings ---
    export_dir: StringProperty(
        name="Export Folder",
        description="Destination folder for exported mesh file",
        subtype='DIR_PATH',
        default="//exports/",
    )
    export_format: EnumProperty(
        name="Format",
        description="Output file format for single-object export",
        items=[
            ('GLB', "GLB (Packed Binary)", "Single self-contained .glb with packed textures"),
            ('FBX', "FBX (Embedded)", "Binary .fbx with embedded textures and sRGB vertex colors"),
        ],
        default='GLB',
    )
    export_pack_images: BoolProperty(
        name="Pack Unsaved Images",
        description="Pack in-memory textures before export so textures never export white",
        default=True,
    )


CLASSES = (HTX_CoreSettings,)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.halftexel = bpy.props.PointerProperty(type=HTX_CoreSettings)


def unregister():
    if hasattr(bpy.types.Scene, "halftexel"):
        del bpy.types.Scene.halftexel
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
