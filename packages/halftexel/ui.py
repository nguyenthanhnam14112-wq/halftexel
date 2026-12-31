# SPDX-License-Identifier: GPL-3.0-or-later
"""Clean N-Panel UI for HalfTexel Core (100% extensions.blender.org ToS compliant)."""

import bpy
from . import uv_trim


class HTX_PT_trim_uv(bpy.types.Panel):
    bl_idname = "VIEW3D_PT_halftexel_trim_uv"
    bl_label = "Trim-Sheet UV"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "HalfTexel"

    def draw(self, context):
        layout = self.layout
        s = context.scene.halftexel
        obj = context.active_object

        tex_w, tex_h = uv_trim.get_active_texture_size(obj, s.tex_width, s.tex_height)
        has_img = uv_trim.has_active_texture_image(obj)
        box = layout.box()
        box.label(
            text=f"{'Active' if has_img else 'Fallback'} Texture: {tex_w} x {tex_h} px",
            icon='TEXTURE',
        )
        if not has_img:
            frow = box.row(align=True)
            frow.prop(s, "tex_width", text="W")
            frow.prop(s, "tex_height", text="H")

        pbox = layout.box()
        pbox.operator("halftexel.trim_painter_modal", text="Trim Painter (3D Overlay)", icon='BRUSH_DATA')
        pbox.prop(s, "painter_overlay_size", slider=True)

        layout.prop(s, "uv_region_mode", expand=True)
        layout.prop(s, "uv_fit_mode")

        if s.uv_region_mode == 'GRID':
            col = layout.column(align=True)
            row = col.row(align=True)
            row.prop(s, "grid_cols")
            row.prop(s, "grid_rows")
            row = col.row(align=True)
            row.prop(s, "cell_col")
            row.prop(s, "cell_row")
            row = col.row(align=True)
            row.prop(s, "cell_span_x")
            row.prop(s, "cell_span_y")

            # Quick directional cell stepper
            nudge_row = layout.row(align=True)
            op = nudge_row.operator("halftexel.nudge_cell", text="", icon='TRIA_LEFT')
            op.dx, op.dy = -1, 0
            op = nudge_row.operator("halftexel.nudge_cell", text="", icon='TRIA_UP')
            op.dx, op.dy = 0, -1
            op = nudge_row.operator("halftexel.nudge_cell", text="", icon='TRIA_DOWN')
            op.dx, op.dy = 0, 1
            op = nudge_row.operator("halftexel.nudge_cell", text="", icon='TRIA_RIGHT')
            op.dx, op.dy = 1, 0
        else:
            col = layout.column(align=True)
            row = col.row(align=True)
            row.prop(s, "px_x")
            row.prop(s, "px_y")
            row = col.row(align=True)
            row.prop(s, "px_w")
            row.prop(s, "px_h")

        if s.uv_fit_mode in ('TEXEL_DENSITY', 'STRIP_REPEAT'):
            layout.prop(s, "pixels_per_meter")

        col = layout.column(align=True)
        rot_row = col.row(align=True)
        rot_row.prop(s, "uv_rotate", expand=True)
        row = col.row(align=True)
        row.prop(s, "uv_flip_u", toggle=True)
        row.prop(s, "uv_flip_v", toggle=True)
        row = col.row(align=True)
        row.prop(s, "uv_scale_u")
        row.prop(s, "uv_scale_v")

        layout.prop(s, "uv_bleed_guard")
        if s.uv_bleed_guard == 'CUSTOM':
            layout.prop(s, "inset_px")

        layout.separator()
        layout.operator("halftexel.map_trim_uv", icon='UV_SYNC_SELECT')

        snap_row = layout.row(align=True)
        snap_row.prop(s, "snap_to_texel_center", text="Center +0.5", toggle=True)
        snap_row.operator("halftexel.snap_uv_pixels", text="Snap Pixels", icon='SNAP_GRID')


class HTX_PT_material(bpy.types.Panel):
    bl_idname = "VIEW3D_PT_halftexel_material"
    bl_label = "PSX Material"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "HalfTexel"

    def draw(self, context):
        layout = self.layout
        s = context.scene.halftexel

        layout.prop(s, "mat_name")
        layout.prop(s, "wire_vertex_color")
        if s.wire_vertex_color:
            layout.prop(s, "vcol_name")
        layout.prop(s, "use_backface_culling")
        layout.prop(s, "use_alpha_clip")
        layout.operator("halftexel.setup_psx_material", icon='MATERIAL')

        if context.scene.view_settings.view_transform != 'Standard':
            warn = layout.box()
            warn.label(
                text=f"View: {context.scene.view_settings.view_transform} (shifts retro colors)",
                icon='INFO',
            )
            warn.operator("halftexel.set_standard_view", icon='COLOR')


class HTX_PT_preflight(bpy.types.Panel):
    bl_idname = "VIEW3D_PT_halftexel_preflight"
    bl_label = "Preflight & Pivot"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "HalfTexel"

    def draw(self, context):
        layout = self.layout
        s = context.scene.halftexel

        layout.prop(s, "tri_budget")
        row = layout.row(align=True)
        row.operator("halftexel.preflight_check", text="Check", icon='CHECKMARK')
        row.operator("halftexel.preflight_autofix", text="Auto-Fix", icon='MODIFIER')

        if s.last_preflight_summary:
            box = layout.box()
            box.label(text=s.last_preflight_summary)

        layout.separator()
        layout.prop(s, "pivot_mode")
        layout.prop(s, "pivot_move_to_origin")
        layout.operator("halftexel.snap_pivot", icon='OBJECT_ORIGIN')


class HTX_PT_export(bpy.types.Panel):
    bl_idname = "VIEW3D_PT_halftexel_export"
    bl_label = "Single Export"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "HalfTexel"

    def draw(self, context):
        layout = self.layout
        s = context.scene.halftexel

        layout.prop(s, "export_dir")
        layout.prop(s, "export_format")
        layout.prop(s, "export_pack_images")
        layout.operator("halftexel.export_single", icon='EXPORT')


CLASSES = (
    HTX_PT_trim_uv,
    HTX_PT_material,
    HTX_PT_preflight,
    HTX_PT_export,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
