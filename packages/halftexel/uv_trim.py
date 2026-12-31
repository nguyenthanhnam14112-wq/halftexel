# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-face pixel-snapped Trim-Sheet UV mapping (Blender 4.2 - 5.3+ safe).

Strictly operates on BMFace.select and loop[uv_layer].uv only.
Never accesses removed Blender 5.0 APIs (BMLoopUV.select, BMLoopUV.select_edge,
MeshUVLoopLayer.vertex_selection, MeshUVLoopLayer.edge_selection).
"""

import math
import bmesh
import bpy
from mathutils import Vector


def get_active_texture_image(obj):
    """Return the active material's first valid Image Texture image, or None."""
    if obj is not None and obj.type == 'MESH':
        mat = obj.active_material
        if mat is not None and mat.node_tree is not None:
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image is not None:
                    if node.image.size[0] > 0 and node.image.size[1] > 0:
                        return node.image
    return None


def has_active_texture_image(obj):
    """Return True if active material has a valid Image Texture with positive dimensions."""
    return get_active_texture_image(obj) is not None


def get_active_texture_size(obj, fallback_w=256, fallback_h=256):
    """Return (width, height) from active material's Image Texture node, or fallback."""
    if obj is not None and obj.type == 'MESH':
        mat = obj.active_material
        if mat is not None and mat.node_tree is not None:
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image is not None:
                    w, h = node.image.size[0], node.image.size[1]
                    if w > 0 and h > 0:
                        return int(w), int(h)
    return max(1, int(fallback_w)), max(1, int(fallback_h))


BLEED_GUARD_DEFAULTS = {
    'NEAREST_EPS': 0.02,
    'HALF_TEXEL': 0.5,
    'NONE': 0.0,
}


def resolve_bleed_guard_px(bleed_guard=None, half_texel_inset=True, inset_px=0.5):
    """Resolve effective UV inset distance in pixels from bleed_guard or legacy flags."""
    if bleed_guard is None:
        return max(0.0, float(inset_px)) if half_texel_inset else 0.0
    if bleed_guard in BLEED_GUARD_DEFAULTS:
        return BLEED_GUARD_DEFAULTS[bleed_guard]
    # 'CUSTOM'
    return max(0.0, float(inset_px)) if half_texel_inset else 0.0


def compute_region_uv_bounds(
    tex_w,
    tex_h,
    region_mode='GRID',
    grid_cols=4,
    grid_rows=4,
    cell_col=0,
    cell_row=0,
    cell_span_x=1,
    cell_span_y=1,
    px_x=0,
    px_y=0,
    px_w=64,
    px_h=64,
    half_texel_inset=True,
    inset_px=0.5,
    bleed_guard=None,
    inset_u=True,
    inset_v=True,
):
    """Compute (u_min, v_min, u_max, v_max) in Blender UV space (origin bottom-left).

    Grid rows and Pixel Y are specified from top-left for artist ergonomics.
    """
    tex_w = max(1, int(tex_w))
    tex_h = max(1, int(tex_h))

    if region_mode == 'PIXEL':
        x0 = max(0, min(int(px_x), tex_w - 1))
        y0 = max(0, min(int(px_y), tex_h - 1))
        rw = max(1, min(int(px_w), tex_w - x0))
        rh = max(1, min(int(px_h), tex_h - y0))
        u_min = x0 / float(tex_w)
        u_max = (x0 + rw) / float(tex_w)
        v_max = 1.0 - (y0 / float(tex_h))
        v_min = 1.0 - ((y0 + rh) / float(tex_h))
        region_px_w = float(rw)
        region_px_h = float(rh)
    else:
        cols = max(1, int(grid_cols))
        rows = max(1, int(grid_rows))
        col = max(0, min(int(cell_col), cols - 1))
        row = max(0, min(int(cell_row), rows - 1))
        sx = max(1, min(int(cell_span_x), cols - col))
        sy = max(1, min(int(cell_span_y), rows - row))
        u_min = col / float(cols)
        u_max = (col + sx) / float(cols)
        v_max = 1.0 - (row / float(rows))
        v_min = 1.0 - ((row + sy) / float(rows))
        region_px_w = (u_max - u_min) * tex_w
        region_px_h = (v_max - v_min) * tex_h

    eff_inset = resolve_bleed_guard_px(
        bleed_guard=bleed_guard,
        half_texel_inset=half_texel_inset,
        inset_px=inset_px,
    )
    if eff_inset > 0.0:
        if inset_u:
            safe_inset_u = min(eff_inset, max(0.0, region_px_w * 0.45)) / float(tex_w)
            u_min += safe_inset_u
            u_max -= safe_inset_u
        if inset_v:
            safe_inset_v = min(eff_inset, max(0.0, region_px_h * 0.45)) / float(tex_h)
            v_min += safe_inset_v
            v_max -= safe_inset_v

    if u_max < u_min:
        mid = 0.5 * (u_min + u_max)
        u_min = u_max = mid
    if v_max < v_min:
        mid = 0.5 * (v_min + v_max)
        v_min = v_max = mid

    return u_min, v_min, u_max, v_max


def _face_local_frame(face, scale_xyz=None):
    """Build deterministic upright (tangent, bitangent) axes for a face normal.

    When `scale_xyz` is supplied (sx, sy, sz > 0), transforms the normal by the inverse
    scale so the resulting frame is orthonormal in the non-uniformly scaled face plane.
    """
    n = face.normal.copy()
    if scale_xyz is not None:
        n = Vector((n.x / scale_xyz[0], n.y / scale_xyz[1], n.z / scale_xyz[2]))
    if n.length_squared < 1e-10:
        return Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0))
    n.normalize()

    world_up = Vector((0.0, 0.0, 1.0))
    if abs(n.dot(world_up)) > 0.92:
        # Horizontal floor/ceiling: align tangent with world +X
        ref = Vector((0.0, 1.0, 0.0))
        tangent = ref.cross(n)
        if tangent.length_squared < 1e-10:
            tangent = Vector((1.0, 0.0, 0.0))
        tangent.normalize()
        bitangent = n.cross(tangent).normalized()
    else:
        # Vertical or angled wall: keep bitangent pointing upward
        tangent = world_up.cross(n)
        if tangent.length_squared < 1e-10:
            tangent = Vector((1.0, 0.0, 0.0))
        tangent.normalize()
        bitangent = n.cross(tangent).normalized()
        if bitangent.z < 0.0:
            bitangent = -bitangent
            tangent = -tangent

    return tangent, bitangent


def _transform_unit_uv(u, v, rotate_deg=0, flip_u=False, flip_v=False, scale_u=1.0, scale_v=1.0):
    """Apply flip, rotation (around 0.5, 0.5), and scale in normalized [0..1] cell space."""
    if flip_u:
        u = 1.0 - u
    if flip_v:
        v = 1.0 - v

    # Shift to center for rotation & scaling
    cu = u - 0.5
    cv = v - 0.5

    rot = int(rotate_deg) % 360
    if rot == 90:
        cu, cv = cv, -cu
    elif rot == 180:
        cu, cv = -cu, -cv
    elif rot == 270:
        cu, cv = -cv, cu

    cu *= float(scale_u)
    cv *= float(scale_v)

    return cu + 0.5, cv + 0.5


def snap_uv_coord(u, v, tex_w, tex_h, to_center=True, clamp_bounds=None):
    """Snap a single (u, v) coordinate to pixel grid (center or corner)."""
    tex_w = max(1, int(tex_w))
    tex_h = max(1, int(tex_h))
    if to_center:
        px = math.floor(u * tex_w) + 0.5
        py = math.floor(v * tex_h) + 0.5
        su = px / float(tex_w)
        sv = py / float(tex_h)
    else:
        su = round(u * tex_w) / float(tex_w)
        sv = round(v * tex_h) / float(tex_h)

    if clamp_bounds is not None:
        u_min, v_min, u_max, v_max = clamp_bounds
        su = max(u_min, min(u_max, su))
        sv = max(v_min, min(v_max, sv))
    return su, sv


def map_faces_to_trim_region(
    obj,
    region_mode='GRID',
    fit_mode='FIT',
    tex_w=256,
    tex_h=256,
    grid_cols=4,
    grid_rows=4,
    cell_col=0,
    cell_row=0,
    cell_span_x=1,
    cell_span_y=1,
    px_x=0,
    px_y=0,
    px_w=64,
    px_h=64,
    pixels_per_meter=64.0,
    rotate_deg=0,
    flip_u=False,
    flip_v=False,
    scale_u=1.0,
    scale_v=1.0,
    half_texel_inset=True,
    inset_px=0.5,
    only_selected_in_edit=True,
    bleed_guard=None,
    face_indices=None,
):
    """Map faces of `obj` onto the specified trim-sheet region.

    Returns (mapped_face_count, (u_min, v_min, u_max, v_max)).
    """
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return 0, (0.0, 0.0, 1.0, 1.0)

    is_edit = obj.mode == 'EDIT'
    if is_edit:
        bm = bmesh.from_edit_mesh(obj.data)
    else:
        bm = bmesh.new()
        bm.from_mesh(obj.data)

    try:
        bm.faces.ensure_lookup_table()
        bm.normal_update()
        uv_layer = bm.loops.layers.uv.verify()

        if face_indices is not None:
            bm.faces.index_update()
            idx_set = set(face_indices)
            target_faces = [f for f in bm.faces if f.index in idx_set and not f.hide]
        elif is_edit and only_selected_in_edit:
            target_faces = [f for f in bm.faces if f.select and not f.hide]
        else:
            target_faces = [f for f in bm.faces if not f.hide]

        rot = int(rotate_deg) % 360
        is_strip_repeat = fit_mode == 'STRIP_REPEAT'
        strip_rot_vertical = rot in (90, 270)

        # Determine raw strip pixel dimensions to detect horizontal vs vertical trim strips.
        # For full-width (horizontal strip) or full-height (vertical strip) repeating strips,
        # keep the repeating axis at exact 0..1 wrap bounds while bleed-guarding the perpendicular axis.
        raw_u0, raw_v0, raw_u1, raw_v1 = compute_region_uv_bounds(
            tex_w=tex_w,
            tex_h=tex_h,
            region_mode=region_mode,
            grid_cols=grid_cols,
            grid_rows=grid_rows,
            cell_col=cell_col,
            cell_row=cell_row,
            cell_span_x=cell_span_x,
            cell_span_y=cell_span_y,
            px_x=px_x,
            px_y=px_y,
            px_w=px_w,
            px_h=px_h,
            bleed_guard='NONE',
        )
        raw_px_w = (raw_u1 - raw_u0) * float(tex_w)
        raw_px_h = (raw_v1 - raw_v0) * float(tex_h)
        strip_repeats_u = raw_px_w >= raw_px_h

        inset_u = True
        inset_v = True
        if is_strip_repeat:
            if strip_repeats_u and raw_u0 <= 1e-6 and raw_u1 >= 1.0 - 1e-6:
                inset_u = False
            elif (not strip_repeats_u) and raw_v0 <= 1e-6 and raw_v1 >= 1.0 - 1e-6:
                inset_v = False

        u_min, v_min, u_max, v_max = compute_region_uv_bounds(
            tex_w=tex_w,
            tex_h=tex_h,
            region_mode=region_mode,
            grid_cols=grid_cols,
            grid_rows=grid_rows,
            cell_col=cell_col,
            cell_row=cell_row,
            cell_span_x=cell_span_x,
            cell_span_y=cell_span_y,
            px_x=px_x,
            px_y=px_y,
            px_w=px_w,
            px_h=px_h,
            half_texel_inset=half_texel_inset,
            inset_px=inset_px,
            bleed_guard=bleed_guard,
            inset_u=inset_u,
            inset_v=inset_v,
        )

        du = u_max - u_min
        dv = v_max - v_min
        region_px_w = max(1.0, raw_px_w)
        region_px_h = max(1.0, raw_px_h)
        ppm = max(1.0, float(pixels_per_meter))

        mapped = 0
        sx_abs = abs(obj.scale.x) if abs(obj.scale.x) > 1e-6 else 1.0
        sy_abs = abs(obj.scale.y) if abs(obj.scale.y) > 1e-6 else 1.0
        sz_abs = abs(obj.scale.z) if abs(obj.scale.z) > 1e-6 else 1.0
        use_world_scale = fit_mode in ('TEXEL_DENSITY', 'STRIP_REPEAT')
        scale_xyz = (sx_abs, sy_abs, sz_abs) if use_world_scale else None
        for face in target_faces:
            loops = list(face.loops)
            if len(loops) < 3:
                continue

            tangent, bitangent = _face_local_frame(face, scale_xyz=scale_xyz)
            if use_world_scale:
                coords = [
                    (
                        Vector((loop.vert.co.x * sx_abs, loop.vert.co.y * sy_abs, loop.vert.co.z * sz_abs)).dot(tangent),
                        Vector((loop.vert.co.x * sx_abs, loop.vert.co.y * sy_abs, loop.vert.co.z * sz_abs)).dot(bitangent),
                    )
                    for loop in loops
                ]
            else:
                coords = [(loop.vert.co.dot(tangent), loop.vert.co.dot(bitangent)) for loop in loops]
            xs = [c[0] for c in coords]
            ys = [c[1] for c in coords]
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
            span_x = max_x - min_x
            span_y = max_y - min_y

            if is_strip_repeat:
                if strip_repeats_u:
                    max_rep = ((span_x if not strip_rot_vertical else span_y) * ppm) / region_px_w
                else:
                    max_rep = ((span_y if not strip_rot_vertical else span_x) * ppm) / region_px_h
            else:
                max_rep = 1.0

            for loop, (lx, ly) in zip(loops, coords):
                if is_strip_repeat:
                    # Keep the strip's thickness axis fitted strictly within [0..1] (never bleeding
                    # across adjacent rows/columns) while locking world pixels_per_meter along the
                    # repeating strip axis, matching _transform_unit_uv handedness across 0/90/180/270 deg.
                    if strip_repeats_u:
                        if not strip_rot_vertical:
                            rep_val = ((lx - min_x) * ppm) / region_px_w
                            fit_val = (ly - min_y) / span_y if span_y > 1e-8 else 0.0
                        else:
                            rep_val = ((ly - min_y) * ppm) / region_px_w
                            fit_val = (lx - min_x) / span_x if span_x > 1e-8 else 0.0
                        if rot in (180, 270):
                            rep_val = max_rep - rep_val
                        if rot in (90, 180):
                            fit_val = 1.0 - fit_val
                        if flip_u:
                            rep_val = max_rep - rep_val
                        if flip_v:
                            fit_val = 1.0 - fit_val
                        tu = rep_val * float(scale_u)
                        tv = (fit_val - 0.5) * float(scale_v) + 0.5
                    else:
                        if not strip_rot_vertical:
                            fit_val = (lx - min_x) / span_x if span_x > 1e-8 else 0.0
                            rep_val = ((ly - min_y) * ppm) / region_px_h
                        else:
                            fit_val = (ly - min_y) / span_y if span_y > 1e-8 else 0.0
                            rep_val = ((lx - min_x) * ppm) / region_px_h
                        if rot in (90, 180):
                            rep_val = max_rep - rep_val
                        if rot in (180, 270):
                            fit_val = 1.0 - fit_val
                        if flip_u:
                            fit_val = 1.0 - fit_val
                        if flip_v:
                            rep_val = max_rep - rep_val
                        tu = (fit_val - 0.5) * float(scale_u) + 0.5
                        tv = rep_val * float(scale_v)

                    u = u_min + tu * du
                    v = v_min + tv * dv
                    if strip_repeats_u:
                        if abs(scale_v - 1.0) < 1e-6:
                            v = max(v_min, min(v_max, v))
                    else:
                        if abs(scale_u - 1.0) < 1e-6:
                            u = max(u_min, min(u_max, u))
                else:
                    if fit_mode == 'TEXEL_DENSITY':
                        # Map world meters directly to texel count inside region
                        nu = ((lx - min_x) * ppm) / region_px_w
                        nv = ((ly - min_y) * ppm) / region_px_h
                    else:
                        nu = (lx - min_x) / span_x if span_x > 1e-8 else 0.0
                        nv = (ly - min_y) / span_y if span_y > 1e-8 else 0.0

                    tu, tv = _transform_unit_uv(
                        nu,
                        nv,
                        rotate_deg=rot,
                        flip_u=flip_u,
                        flip_v=flip_v,
                        scale_u=scale_u,
                        scale_v=scale_v,
                    )
                    u = u_min + tu * du
                    v = v_min + tv * dv
                    if fit_mode == 'FIT' and abs(scale_u - 1.0) < 1e-6 and abs(scale_v - 1.0) < 1e-6:
                        # Clamp strictly inside inset bounds to prevent float drift across seams
                        u = max(u_min, min(u_max, u))
                        v = max(v_min, min(v_max, v))
                loop[uv_layer].uv = (u, v)

            mapped += 1

        if is_edit:
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        else:
            bm.to_mesh(obj.data)
            obj.data.update()

        return mapped, (u_min, v_min, u_max, v_max)
    finally:
        if not is_edit:
            bm.free()


def snap_existing_uvs(obj, tex_w=256, tex_h=256, to_center=True, clamp_to_unit=True):
    """Snap existing UVs of selected faces (Edit) or all faces (Object) to pixel grid."""
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return 0

    is_edit = obj.mode == 'EDIT'
    if is_edit:
        bm = bmesh.from_edit_mesh(obj.data)
    else:
        bm = bmesh.new()
        bm.from_mesh(obj.data)

    try:
        uv_layer = bm.loops.layers.uv.verify()
        faces = [f for f in bm.faces if (not is_edit or f.select) and not f.hide]
        eps_u = 0.5 / max(1, int(tex_w)) if to_center else 0.0
        eps_v = 0.5 / max(1, int(tex_h)) if to_center else 0.0

        loop_count = 0
        for face in faces:
            face_us = [lp[uv_layer].uv.x for lp in face.loops]
            face_vs = [lp[uv_layer].uv.y for lp in face.loops]
            # Only clamp axes whose UVs stay inside [0, 1]; preserve tiling UVs outside [0, 1] (e.g. STRIP_REPEAT)
            clamp_u = clamp_to_unit and bool(face_us) and (min(face_us) >= -1e-4 and max(face_us) <= 1.0 + 1e-4)
            clamp_v = clamp_to_unit and bool(face_vs) and (min(face_vs) >= -1e-4 and max(face_vs) <= 1.0 + 1e-4)
            for loop in face.loops:
                uv = loop[uv_layer].uv
                su, sv = snap_uv_coord(
                    uv.x, uv.y, tex_w, tex_h, to_center=to_center, clamp_bounds=None
                )
                if clamp_u:
                    su = max(eps_u, min(1.0 - eps_u, su))
                if clamp_v:
                    sv = max(eps_v, min(1.0 - eps_v, sv))
                loop[uv_layer].uv = (su, sv)
                loop_count += 1

        if is_edit:
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        else:
            bm.to_mesh(obj.data)
            obj.data.update()

        return loop_count
    finally:
        if not is_edit:
            bm.free()


def count_seam_bleed_risks(
    obj, tex_w=256, tex_h=256, grid_cols=4, grid_rows=4, bleed_guard='NEAREST_EPS', min_px_margin=None
):
    """Return count of UV loops sitting closer than the bleed-guard threshold to any trim cell boundary."""
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return 0

    if min_px_margin is None:
        margin = 0.35 if bleed_guard == 'HALF_TEXEL' else 0.01
    else:
        margin = max(0.0, float(min_px_margin))

    is_edit = obj.mode == 'EDIT'
    if is_edit:
        bm = bmesh.from_edit_mesh(obj.data)
    else:
        bm = bmesh.new()
        bm.from_mesh(obj.data)

    try:
        uv_layer = bm.loops.layers.uv.active
        if uv_layer is None:
            return 0

        cell_w_px = float(max(1, tex_w)) / float(max(1, grid_cols))
        cell_h_px = float(max(1, tex_h)) / float(max(1, grid_rows))
        risky = 0
        for face in bm.faces:
            if face.hide:
                continue
            for loop in face.loops:
                uv = loop[uv_layer].uv
                px = (uv.x % 1.0) * tex_w
                py = (uv.y % 1.0) * tex_h
                dist_x = min(px % cell_w_px, cell_w_px - (px % cell_w_px))
                dist_y = min(py % cell_h_px, cell_h_px - (py % cell_h_px))
                if dist_x < margin or dist_y < margin:
                    risky += 1
        return risky
    finally:
        if not is_edit:
            bm.free()


def _get_uv_target_meshes(context):
    """Return all relevant mesh objects for UV mapping (multi-object Edit or Object Mode)."""
    if context.mode == 'EDIT_MESH':
        objs = [o for o in context.objects_in_mode if o is not None and o.type == 'MESH']
        if objs:
            return objs
    objs = [o for o in context.selected_objects if o is not None and o.type == 'MESH']
    if not objs and context.active_object is not None and context.active_object.type == 'MESH':
        objs = [context.active_object]
    return objs


class HTX_OT_map_trim_uv(bpy.types.Operator):
    bl_idname = "halftexel.map_trim_uv"
    bl_label = "Apply Trim Cell UV"
    bl_description = "Map selected faces (Edit Mode) or all faces (Object Mode) onto the trim region with half-texel inset"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return len(_get_uv_target_meshes(context)) > 0

    def execute(self, context):
        s = context.scene.halftexel
        targets = _get_uv_target_meshes(context)
        total_mapped = 0
        last_w, last_h = s.tex_width, s.tex_height
        for obj in targets:
            tex_w, tex_h = get_active_texture_size(obj, s.tex_width, s.tex_height)
            last_w, last_h = tex_w, tex_h
            mapped, _ = map_faces_to_trim_region(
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
            )
            total_mapped += mapped
        if total_mapped == 0:
            self.report({'WARNING'}, "No faces mapped (select faces in Edit Mode)")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Mapped {total_mapped} face(s) on {last_w}x{last_h}px sheet")
        return {'FINISHED'}


class HTX_OT_snap_uv_pixels(bpy.types.Operator):
    bl_idname = "halftexel.snap_uv_pixels"
    bl_label = "Snap UVs to Pixel Grid"
    bl_description = "Snap existing UVs of selected or all faces onto pixel centers or corners"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return len(_get_uv_target_meshes(context)) > 0

    def execute(self, context):
        s = context.scene.halftexel
        targets = _get_uv_target_meshes(context)
        total_loops = 0
        last_w, last_h = s.tex_width, s.tex_height
        for obj in targets:
            tex_w, tex_h = get_active_texture_size(obj, s.tex_width, s.tex_height)
            last_w, last_h = tex_w, tex_h
            total_loops += snap_existing_uvs(
                obj,
                tex_w=tex_w,
                tex_h=tex_h,
                to_center=s.snap_to_texel_center,
                clamp_to_unit=True,
            )
        self.report({'INFO'}, f"Snapped {total_loops} UV loop(s) to {last_w}x{last_h}px grid")
        return {'FINISHED'}


class HTX_OT_nudge_cell(bpy.types.Operator):
    bl_idname = "halftexel.nudge_cell"
    bl_label = "Nudge Trim Cell"
    bl_description = "Move target trim grid cell and immediately reapply UVs"
    bl_options = {'REGISTER', 'UNDO'}

    dx: bpy.props.IntProperty(default=0)
    dy: bpy.props.IntProperty(default=0)

    @classmethod
    def poll(cls, context):
        return len(_get_uv_target_meshes(context)) > 0

    def execute(self, context):
        s = context.scene.halftexel
        s.cell_col = (s.cell_col + self.dx) % max(1, s.grid_cols)
        s.cell_row = (s.cell_row + self.dy) % max(1, s.grid_rows)
        return bpy.ops.halftexel.map_trim_uv()


CLASSES = (
    HTX_OT_map_trim_uv,
    HTX_OT_snap_uv_pixels,
    HTX_OT_nudge_cell,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
