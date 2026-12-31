# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive 3D-Viewport GPU Trim-Sheet Overlay & Click-to-Paint Face Modal Operator.

100% Blender 4.2 - 5.3+ modern GPU API:
- gpu.shader.from_builtin('IMAGE') & 'UNIFORM_COLOR'
- gpu.texture.from_image(img)
- bpy.types.SpaceView3D.draw_handler_add(..., 'WINDOW', 'POST_PIXEL')
- DPI-aware ui_scale sizing
- Zero bgl, zero Image.bindcode, zero external wheels.
"""

import bmesh
import blf
import bpy
import gpu
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils.bvhtree import BVHTree

from . import uv_trim

_ACTIVE_HANDLES = set()
_ACTIVE_AREA_IDS = set()
_ROTATE_CYCLE = ('0', '90', '180', '270')


def _left_chrome_inset(area, region=None):
    """Return pixel width of an overlapping left TOOLS toolbar inside the 3D Viewport."""
    if area is None:
        return 0
    reg_x = region.x if region is not None else area.x
    inset = 0
    for reg in area.regions:
        if reg.type == 'TOOLS' and reg.width > 1 and reg.height > 1:
            overlap = (reg.x + reg.width) - reg_x
            if overlap > 0 and reg.x <= reg_x + 8:
                inset = max(inset, int(overlap))
    return inset


def compute_overlay_rect(
    region_w, region_h, base_size=240, ui_scale=1.0, left_pad=22, bottom_pad=46, left_inset=0
):
    """Compute DPI-scaled (x0, y0, w, h) overlay rectangle clearing left TOOLS chrome."""
    scale = max(0.5, float(ui_scale))
    pad_x = int(round(left_pad * scale))
    pad_y = int(round(bottom_pad * scale))
    chrome_x = int(left_inset) + int(round(14 * scale)) if int(left_inset) > 0 else 0
    x0 = max(pad_x, chrome_x)
    header_reserve = int(round(56 * scale))
    max_w = max(96, int(region_w) - x0 - pad_x)
    max_h = max(96, int(region_h) - pad_y - header_reserve)
    size = int(round(max(120, int(base_size)) * scale))
    size = max(96, min(size, max_w, max_h))
    return (x0, pad_y, size, size)


def point_in_rect(mx, my, rect):
    """Return True if pixel point (mx, my) lies inside rect (x0, y0, w, h)."""
    x0, y0, w, h = rect
    return (x0 <= mx <= x0 + w) and (y0 <= my <= y0 + h)


def _cursor_in_chrome_region(area, win_x, win_y):
    """Return True if window pixel (win_x, win_y) lies over N-panel, Toolbar, or Header chrome."""
    if area is None:
        return False
    for reg in area.regions:
        if reg.type in {'UI', 'TOOLS', 'HEADER', 'TOOL_HEADER', 'FOOTER'} and reg.width > 1 and reg.height > 1:
            if (reg.x <= win_x <= reg.x + reg.width) and (reg.y <= win_y <= reg.y + reg.height):
                return True
    return False


def point_to_grid_cell(mx, my, rect, cols, rows):
    """Map viewport pixel (mx, my) inside rect to top-left 0-based (col, row)."""
    x0, y0, w, h = rect
    cols = max(1, int(cols))
    rows = max(1, int(rows))
    nx = (float(mx) - x0) / max(1.0, float(w))
    ny_bottom = (float(my) - y0) / max(1.0, float(h))
    ny_top = 1.0 - ny_bottom
    col = max(0, min(cols - 1, int(nx * cols)))
    row = max(0, min(rows - 1, int(ny_top * rows)))
    return col, row


def drag_cells_to_span(start_cell, end_cell, cols, rows):
    """Convert two grid cell corners into clamped (col, row, span_x, span_y)."""
    cols = max(1, int(cols))
    rows = max(1, int(rows))
    c0 = max(0, min(cols - 1, int(start_cell[0])))
    r0 = max(0, min(rows - 1, int(start_cell[1])))
    c1 = max(0, min(cols - 1, int(end_cell[0])))
    r1 = max(0, min(rows - 1, int(end_cell[1])))
    col = min(c0, c1)
    row = min(r0, r1)
    span_x = abs(c1 - c0) + 1
    span_y = abs(r1 - r0) + 1
    return col, row, span_x, span_y


def cycle_rotation_enum(current, reverse=False):
    """Step uv_rotate enum string by +90 deg (or -90 deg when reverse=True)."""
    try:
        idx = _ROTATE_CYCLE.index(str(current))
    except ValueError:
        idx = 0
    step = -1 if reverse else 1
    return _ROTATE_CYCLE[(idx + step) % 4]


def _raycast_single_mesh(obj, ray_origin_world, ray_dir_world):
    """Raycast world ray against `obj` (supports live Edit Mode BMesh and Object Mode)."""
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return None
    mw = obj.matrix_world
    try:
        mw_inv = mw.inverted()
    except ValueError:
        return None

    origin_local = mw_inv @ ray_origin_world
    target_local = mw_inv @ (ray_origin_world + ray_dir_world)
    dir_local = target_local - origin_local
    if dir_local.length_squared < 1e-12:
        return None
    dir_local.normalize()

    if obj.mode == 'EDIT':
        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        if len(bm.faces) == 0:
            return None
        bm.faces.index_update()
        has_hidden = any(f.hide for f in bm.faces)
        if has_hidden:
            bm.verts.index_update()
            vis_faces = [f for f in bm.faces if not f.hide and len(f.verts) >= 3]
            if not vis_faces:
                return None
            verts_co = [v.co.copy() for v in bm.verts]
            vis_polys = [tuple(v.index for v in f.verts) for f in vis_faces]
            vis_indices = [f.index for f in vis_faces]
            bvh = BVHTree.FromPolygons(verts_co, vis_polys)
            hit_loc, _hit_n, poly_idx, _hit_dist = bvh.ray_cast(origin_local, dir_local)
            if hit_loc is None or poly_idx is None or poly_idx < 0 or poly_idx >= len(vis_indices):
                return None
            face_idx = vis_indices[poly_idx]
        else:
            bvh = BVHTree.FromBMesh(bm)
            hit_loc, _hit_n, face_idx, _hit_dist = bvh.ray_cast(origin_local, dir_local)
            if hit_loc is None or face_idx is None:
                return None
            if face_idx < 0 or face_idx >= len(bm.faces) or bm.faces[face_idx].hide:
                return None
        hit_world = mw @ hit_loc
        dist_sq = (hit_world - ray_origin_world).length_squared
        return (dist_sq, obj, int(face_idx), hit_world)

    success, hit_loc, _hit_n, face_idx = obj.ray_cast(origin_local, dir_local)
    if not success or face_idx < 0:
        return None
    hit_world = mw @ hit_loc
    dist_sq = (hit_world - ray_origin_world).length_squared
    return (dist_sq, obj, int(face_idx), hit_world)


def raycast_mesh_face_from_ray(context, ray_origin, ray_dir):
    """Cast a world-space ray across visible mesh objects and return closest (obj, face_idx, hit_world)."""
    if context.mode == 'EDIT_MESH':
        candidates = [o for o in context.objects_in_mode if o is not None and o.type == 'MESH']
    else:
        candidates = [o for o in context.visible_objects if o is not None and o.type == 'MESH']

    best = None
    for obj in candidates:
        if obj.hide_viewport or obj.hide_get():
            continue
        res = _raycast_single_mesh(obj, ray_origin, ray_dir)
        if res is not None:
            if best is None or res[0] < best[0]:
                best = res
    if best is None:
        return None, -1, None
    return best[1], best[2], best[3]


def paint_face_with_settings(obj, face_indices, s):
    """Apply active HalfTexel trim settings `s` to `face_indices` (or selected/all if None)."""
    tex_w, tex_h = uv_trim.get_active_texture_size(obj, s.tex_width, s.tex_height)
    return uv_trim.map_faces_to_trim_region(
        obj,
        region_mode=s.uv_region_mode,
        fit_mode=s.uv_fit_mode,
        tex_w=tex_w,
        tex_h=tex_h,
        grid_cols=s.grid_cols,
        grid_rows=s.grid_rows,
        cell_col=s.cell_col,
        cell_row=s.cell_row,
        cell_span_x=s.cell_span_x,
        cell_span_y=s.cell_span_y,
        px_x=s.px_x,
        px_y=s.px_y,
        px_w=s.px_w,
        px_h=s.px_h,
        pixels_per_meter=s.pixels_per_meter,
        rotate_deg=int(s.uv_rotate),
        flip_u=s.uv_flip_u,
        flip_v=s.uv_flip_v,
        scale_u=s.uv_scale_u,
        scale_v=s.uv_scale_v,
        half_texel_inset=s.half_texel_inset,
        inset_px=s.inset_px,
        bleed_guard=s.uv_bleed_guard,
        face_indices=face_indices,
    )


def _draw_filled_rect(shader, x0, y0, w, h, color):
    coords = ((x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h))
    indices = ((0, 1, 2), (2, 3, 0))
    batch = batch_for_shader(shader, 'TRIS', {"pos": coords}, indices=indices)
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_rect_outline(shader, x0, y0, w, h, color, line_width=1.5):
    coords = ((x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h))
    gpu.state.line_width_set(line_width)
    batch = batch_for_shader(shader, 'LINE_LOOP', {"pos": coords})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def _resolve_overlay_image(context):
    obj = context.active_object
    img = uv_trim.get_active_texture_image(obj)
    if img is not None:
        return img
    for o in context.selected_objects:
        img = uv_trim.get_active_texture_image(o)
        if img is not None:
            return img
    return None


def _get_overlay_image_shader():
    """Use Rec.709 sRGB output shader on Blender 5.x for accurate bpy.types.Image brightness, falling back to IMAGE on 4.2/4.5."""
    try:
        return gpu.shader.from_builtin('IMAGE_SCENE_LINEAR_TO_REC709_SRGB')
    except ValueError:
        return gpu.shader.from_builtin('IMAGE')


def _draw_trim_overlay_px(op, context):
    if context.area != op._target_area:
        return
    region = context.region
    if region is None:
        return

    s = context.scene.halftexel
    ui_scale = getattr(context.preferences.system, "ui_scale", 1.0)
    left_inset = _left_chrome_inset(context.area, region)
    rect = compute_overlay_rect(
        region.width, region.height, base_size=s.painter_overlay_size, ui_scale=ui_scale, left_inset=left_inset
    )
    op._overlay_rect = rect
    x0, y0, rw, rh = rect

    color_shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    prev_depth = gpu.state.depth_test_get()
    gpu.state.depth_test_set('NONE')
    gpu.state.blend_set('ALPHA')

    try:
        # Dark backing plate + top HUD title bar + bottom hint bar
        pad = int(round(6 * ui_scale))
        bar_h = int(round(24 * ui_scale))
        hint_h = int(round(20 * ui_scale))
        _draw_filled_rect(
            color_shader,
            x0 - pad,
            y0 - pad,
            rw + pad * 2,
            rh + pad * 2 + bar_h,
            (0.06, 0.08, 0.11, 0.94),
        )
        hint_txt = "LMB: Pick/Paint | Drag: Span | R: Rot | F/V: Flip | Shift+Click: Sel | ESC: Done"
        hint_w = max(rw + pad * 2, int(round(446 * ui_scale)))
        _draw_filled_rect(
            color_shader,
            x0 - pad,
            y0 - pad - hint_h - int(round(4 * ui_scale)),
            hint_w,
            hint_h,
            (0.06, 0.08, 0.11, 0.88),
        )

        # Draw bound texture via modern gpu.texture.from_image + sRGB-accurate shader
        img = _resolve_overlay_image(context)
        drew_tex = False
        if img is not None:
            try:
                gpu_tex = gpu.texture.from_image(img)
                img_shader = _get_overlay_image_shader()
                coords = ((x0, y0), (x0 + rw, y0), (x0 + rw, y0 + rh), (x0, y0 + rh))
                uvs = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
                indices = ((0, 1, 2), (2, 3, 0))
                batch = batch_for_shader(img_shader, 'TRIS', {"pos": coords, "texCoord": uvs}, indices=indices)
                img_shader.bind()
                img_shader.uniform_sampler("image", gpu_tex)
                batch.draw(img_shader)
                drew_tex = True
            except Exception:
                drew_tex = False

        if not drew_tex:
            _draw_filled_rect(color_shader, x0, y0, rw, rh, (0.14, 0.16, 0.20, 0.95))

        # Grid overlay lines
        cols = max(1, int(s.grid_cols))
        rows = max(1, int(s.grid_rows))
        line_verts = []
        for c in range(cols + 1):
            lx = x0 + (c / float(cols)) * rw
            line_verts.append((lx, y0))
            line_verts.append((lx, y0 + rh))
        for r in range(rows + 1):
            ly = y0 + (r / float(rows)) * rh
            line_verts.append((x0, ly))
            line_verts.append((x0 + rw, ly))

        gpu.state.line_width_set(1.0)
        grid_batch = batch_for_shader(color_shader, 'LINES', {"pos": line_verts})
        color_shader.bind()
        color_shader.uniform_float("color", (0.85, 0.90, 0.95, 0.45))
        grid_batch.draw(color_shader)

        # Highlight hovered cell in gold
        if op._hover_cell is not None:
            hc, hr = op._hover_cell
            hx = x0 + (hc / float(cols)) * rw
            hy = y0 + (1.0 - (hr + 1) / float(rows)) * rh
            hw = rw / float(cols)
            hh = rh / float(rows)
            _draw_filled_rect(color_shader, hx, hy, hw, hh, (0.96, 0.78, 0.24, 0.24))
            _draw_rect_outline(color_shader, hx, hy, hw, hh, (0.98, 0.82, 0.28, 0.90), line_width=1.5)

        # Highlight active region (GRID or PIXEL) in crisp mint-emerald
        if img is not None and img.size[0] > 0 and img.size[1] > 0:
            tex_w, tex_h = int(img.size[0]), int(img.size[1])
        else:
            tex_w, tex_h = uv_trim.get_active_texture_size(context.active_object, s.tex_width, s.tex_height)
        u0, v0, u1, v1 = uv_trim.compute_region_uv_bounds(
            tex_w=tex_w,
            tex_h=tex_h,
            region_mode=s.uv_region_mode,
            grid_cols=cols,
            grid_rows=rows,
            cell_col=s.cell_col,
            cell_row=s.cell_row,
            cell_span_x=s.cell_span_x,
            cell_span_y=s.cell_span_y,
            px_x=s.px_x,
            px_y=s.px_y,
            px_w=s.px_w,
            px_h=s.px_h,
            bleed_guard='NONE',
        )
        sx = x0 + u0 * rw
        sy = y0 + v0 * rh
        sw = max(2.0, (u1 - u0) * rw)
        sh = max(2.0, (v1 - v0) * rh)
        _draw_filled_rect(color_shader, sx, sy, sw, sh, (0.28, 0.84, 0.62, 0.28))
        _draw_rect_outline(color_shader, sx, sy, sw, sh, (0.31, 0.92, 0.68, 1.0), line_width=2.5)

        # Outer overlay frame
        _draw_rect_outline(
            color_shader,
            x0 - pad,
            y0 - pad,
            rw + pad * 2,
            rh + pad * 2 + bar_h,
            (0.31, 0.81, 0.61, 0.85),
            line_width=1.5,
        )

        # Crisp BLF HUD text
        font_id = 0
        blf.size(font_id, max(10.0, 11.5 * ui_scale))
        blf.color(font_id, 0.94, 0.97, 0.96, 1.0)
        flips = ("U" if s.uv_flip_u else "") + ("V" if s.uv_flip_v else "")
        flip_lbl = f" Flip:{flips}" if flips else ""
        if s.uv_region_mode == 'GRID':
            hdr = f"Trim ({s.cell_col},{s.cell_row}) {s.cell_span_x}x{s.cell_span_y} | {s.uv_rotate}°{flip_lbl}"
        else:
            hdr = f"Px ({s.px_x},{s.px_y} {s.px_w}x{s.px_h}) | {s.uv_rotate}°{flip_lbl}"
        blf.position(font_id, x0, y0 + rh + int(round(7 * ui_scale)), 0)
        blf.draw(font_id, hdr)

        if not drew_tex:
            blf.size(font_id, max(9.0, 10.5 * ui_scale))
            blf.color(font_id, 0.88, 0.78, 0.42, 0.95)
            blf.position(font_id, x0 + int(round(8 * ui_scale)), y0 + rh * 0.5, 0)
            blf.draw(font_id, "Assign image to material")

        blf.size(font_id, max(9.0, 10.0 * ui_scale))
        blf.color(font_id, 0.84, 0.90, 0.94, 0.98)
        blf.position(font_id, x0, y0 - pad - int(round(17 * ui_scale)), 0)
        blf.draw(font_id, hint_txt)
    finally:
        gpu.state.line_width_set(1.0)
        gpu.state.blend_set('NONE')
        gpu.state.depth_test_set(prev_depth)


class HTX_OT_trim_painter_modal(bpy.types.Operator):
    bl_idname = "halftexel.trim_painter_modal"
    bl_label = "Interactive Trim Painter"
    bl_description = (
        "Show live 3D-Viewport Trim-Sheet overlay: click/drag cells on overlay, "
        "click mesh faces to paint UVs, R rotate, F/V flip, Shift+Click apply to selection"
    )
    bl_options = {'REGISTER', 'UNDO'}

    _handle = None
    _target_area = None
    _target_area_id = None
    _overlay_rect = (70, 46, 240, 240)
    _hover_cell = None
    _dragging_overlay = False
    _drag_start_cell = None
    _overlay_shift_apply = False
    _painting_3d = False
    _painted_stroke_set = None
    _last_painted_target = None
    _painted_any = False

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def _cleanup(self, context):
        if self._handle is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
            except ValueError:
                pass
            _ACTIVE_HANDLES.discard(self._handle)
            self._handle = None
        if self._target_area_id is not None:
            _ACTIVE_AREA_IDS.discard(self._target_area_id)
            self._target_area_id = None
        if context is not None and context.workspace is not None:
            try:
                context.workspace.status_text_set(None)
            except Exception:
                pass
        if self._target_area is not None:
            try:
                self._target_area.tag_redraw()
            except ReferenceError:
                pass

    def _repaint_last_target(self, context):
        if self._last_painted_target is None:
            return
        obj_name, face_idx = self._last_painted_target
        obj = bpy.data.objects.get(obj_name)
        if obj is None or obj.type != 'MESH':
            return
        s = context.scene.halftexel
        paint_face_with_settings(obj, [face_idx], s)
        self._painted_any = True

    def _paint_under_cursor(self, context, event):
        region = context.region
        rv3d = context.region_data
        if region is None or rv3d is None:
            return False
        coord = (event.mouse_region_x, event.mouse_region_y)
        ray_dir = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
        ray_origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
        hit_obj, face_idx, _ = raycast_mesh_face_from_ray(context, ray_origin, ray_dir)
        if hit_obj is None or face_idx < 0:
            return False
        key = (hit_obj.name, face_idx)
        if self._painted_stroke_set is not None and key in self._painted_stroke_set:
            return False
        s = context.scene.halftexel
        mapped, _ = paint_face_with_settings(hit_obj, [face_idx], s)
        if mapped > 0:
            if self._painted_stroke_set is not None:
                self._painted_stroke_set.add(key)
            self._last_painted_target = key
            self._painted_any = True
            return True
        return False

    def _apply_to_selection(self, context):
        s = context.scene.halftexel
        targets = uv_trim._get_uv_target_meshes(context)
        total = 0
        for obj in targets:
            mapped, _ = paint_face_with_settings(obj, None, s)
            total += mapped
        if total > 0:
            self._painted_any = True
            self.report({'INFO'}, f"Applied trim cell to {total} face(s)")
        else:
            self.report({'WARNING'}, "No selected faces to paint")

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            self.report({'WARNING'}, "Interactive Trim Painter requires a 3D Viewport")
            return {'CANCELLED'}

        area_id = context.area.as_pointer()
        if area_id in _ACTIVE_AREA_IDS:
            self.report({'INFO'}, "Interactive Trim Painter is already active in this viewport (press ESC to exit)")
            return {'CANCELLED'}

        self._target_area = context.area
        self._target_area_id = area_id
        _ACTIVE_AREA_IDS.add(area_id)
        s = context.scene.halftexel
        ui_scale = getattr(context.preferences.system, "ui_scale", 1.0)
        if context.region is not None:
            left_inset = _left_chrome_inset(context.area, context.region)
            self._overlay_rect = compute_overlay_rect(
                context.region.width,
                context.region.height,
                base_size=s.painter_overlay_size,
                ui_scale=ui_scale,
                left_inset=left_inset,
            )
        self._hover_cell = None
        self._dragging_overlay = False
        self._drag_start_cell = None
        self._overlay_shift_apply = False
        self._painting_3d = False
        self._painted_stroke_set = set()
        self._last_painted_target = None
        self._painted_any = False

        self._handle = bpy.types.SpaceView3D.draw_handler_add(
            _draw_trim_overlay_px, (self, context), 'WINDOW', 'POST_PIXEL'
        )
        _ACTIVE_HANDLES.add(self._handle)
        context.workspace.status_text_set(
            "HalfTexel Trim Painter | LMB Overlay: Pick/Drag Cell | LMB Mesh: Paint Face | "
            "Shift+LMB: Apply Selection | R: Rotate | F/V: Flip U/V | Arrows: Nudge | RMB/ESC: Exit"
        )
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._cleanup(context)

    def modal(self, context, event):
        if self._target_area is not None:
            try:
                self._target_area.tag_redraw()
            except ReferenceError:
                self._cleanup(context)
                return {'CANCELLED'}

        # Pass through 3D navigation events freely
        if event.type in {
            'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM',
            'NUMPAD_0', 'NUMPAD_1', 'NUMPAD_2', 'NUMPAD_3', 'NUMPAD_4',
            'NUMPAD_5', 'NUMPAD_6', 'NUMPAD_7', 'NUMPAD_8', 'NUMPAD_9', 'NUMPAD_PERIOD',
        }:
            return {'PASS_THROUGH'}

        # ESC always exits cleanly from anywhere
        if event.type == 'ESC' and event.value == 'PRESS':
            self._cleanup(context)
            return {'FINISHED'} if self._painted_any else {'CANCELLED'}

        mx, my = event.mouse_region_x, event.mouse_region_y
        region = context.region
        outside_canvas = (
            region is None
            or mx < 0
            or my < 0
            or mx > region.width
            or my > region.height
            or _cursor_in_chrome_region(context.area, event.mouse_x, event.mouse_y)
        )
        if outside_canvas and not self._dragging_overlay and not self._painting_3d:
            self._hover_cell = None
            return {'PASS_THROUGH'}

        # Canvas exit keys (so N-panel editing with Enter/Right-Click/Arrows passes through above!)
        if event.type in {'RIGHTMOUSE', 'RET', 'SPACE'} and event.value == 'PRESS':
            self._cleanup(context)
            return {'FINISHED'} if self._painted_any else {'CANCELLED'}

        s = context.scene.halftexel

        # Hotkeys: Rotate / Flip / Arrow Nudge
        if event.value == 'PRESS':
            if event.type == 'R':
                s.uv_rotate = cycle_rotation_enum(s.uv_rotate, reverse=event.shift)
                self._repaint_last_target(context)
                return {'RUNNING_MODAL'}
            if event.type == 'F':
                s.uv_flip_u = not s.uv_flip_u
                self._repaint_last_target(context)
                return {'RUNNING_MODAL'}
            if event.type == 'V':
                s.uv_flip_v = not s.uv_flip_v
                self._repaint_last_target(context)
                return {'RUNNING_MODAL'}
            if event.type in {'LEFT_ARROW', 'RIGHT_ARROW', 'UP_ARROW', 'DOWN_ARROW'}:
                dx = -1 if event.type == 'LEFT_ARROW' else (1 if event.type == 'RIGHT_ARROW' else 0)
                dy = -1 if event.type == 'UP_ARROW' else (1 if event.type == 'DOWN_ARROW' else 0)
                s.uv_region_mode = 'GRID'
                s.cell_col = (s.cell_col + dx) % max(1, s.grid_cols)
                s.cell_row = (s.cell_row + dy) % max(1, s.grid_rows)
                self._repaint_last_target(context)
                return {'RUNNING_MODAL'}

        in_overlay = point_in_rect(mx, my, self._overlay_rect)

        if event.type == 'MOUSEMOVE':
            if self._dragging_overlay and self._drag_start_cell is not None:
                # Keep updating drag span even when mouse moves slightly past overlay edge
                cell = point_to_grid_cell(mx, my, self._overlay_rect, s.grid_cols, s.grid_rows)
                self._hover_cell = cell
                c, r, sx, sy = drag_cells_to_span(self._drag_start_cell, cell, s.grid_cols, s.grid_rows)
                s.uv_region_mode = 'GRID'
                s.cell_col = c
                s.cell_row = r
                s.cell_span_x = sx
                s.cell_span_y = sy
            elif in_overlay:
                self._hover_cell = point_to_grid_cell(mx, my, self._overlay_rect, s.grid_cols, s.grid_rows)
            else:
                self._hover_cell = None
                if self._painting_3d:
                    self._paint_under_cursor(context, event)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE':
            if event.value == 'PRESS':
                if in_overlay:
                    cell = point_to_grid_cell(mx, my, self._overlay_rect, s.grid_cols, s.grid_rows)
                    self._dragging_overlay = True
                    self._drag_start_cell = cell
                    self._overlay_shift_apply = bool(event.shift)
                    s.uv_region_mode = 'GRID'
                    s.cell_col, s.cell_row = cell
                    s.cell_span_x = 1
                    s.cell_span_y = 1
                    return {'RUNNING_MODAL'}

                if event.shift:
                    self._apply_to_selection(context)
                    return {'RUNNING_MODAL'}

                self._painting_3d = True
                self._painted_stroke_set = set()
                self._paint_under_cursor(context, event)
                return {'RUNNING_MODAL'}

            if event.value == 'RELEASE':
                was_overlay_drag = self._dragging_overlay
                should_apply = was_overlay_drag and (event.shift or self._overlay_shift_apply)
                self._dragging_overlay = False
                self._drag_start_cell = None
                self._overlay_shift_apply = False
                self._painting_3d = False
                self._painted_stroke_set = set()
                if should_apply:
                    self._apply_to_selection(context)
                return {'RUNNING_MODAL'}

        return {'RUNNING_MODAL'}


CLASSES = (HTX_OT_trim_painter_modal,)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for handle in list(_ACTIVE_HANDLES):
        try:
            bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
        except ValueError:
            pass
    _ACTIVE_HANDLES.clear()
    _ACTIVE_AREA_IDS.clear()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
