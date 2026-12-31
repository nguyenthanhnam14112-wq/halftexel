# SPDX-License-Identifier: GPL-3.0-or-later
"""Mesh preflight inspection, auto-fix, and pivot snapping utilities."""

import bmesh
import bpy
from mathutils import Matrix, Vector


def _count_triangles(mesh):
    """Count exact triangulated face count without mutating mesh."""
    tris = 0
    for poly in mesh.polygons:
        n = len(poly.vertices)
        if n >= 3:
            tris += n - 2
    return tris


def inspect_mesh_object(obj, tri_budget=1000):
    """Inspect a single mesh object and return a structured report dict."""
    issues = []
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return {"name": "", "tris": 0, "issues": ["Not a mesh object"]}

    mesh = obj.data
    is_edit = obj.mode == 'EDIT'

    sx, sy, sz = obj.scale.x, obj.scale.y, obj.scale.z
    if min(sx, sy, sz) < 0.0:
        issues.append("Negative scale (flipped normals)")
    elif (abs(sx - 1.0) > 1e-4) or (abs(sy - 1.0) > 1e-4) or (abs(sz - 1.0) > 1e-4):
        issues.append(f"Unapplied scale ({sx:.2f}, {sy:.2f}, {sz:.2f})")

    if is_edit:
        bm = bmesh.from_edit_mesh(mesh)
        tris = sum(max(0, len(f.verts) - 2) for f in bm.faces)
        has_uv = len(bm.loops.layers.uv) > 0
        loose_verts = sum(1 for v in bm.verts if not v.link_faces)
        loose_edges = sum(1 for e in bm.edges if not e.link_faces)
    else:
        tris = _count_triangles(mesh)
        has_uv = len(mesh.uv_layers) > 0
        bm = bmesh.new()
        try:
            bm.from_mesh(mesh)
            loose_verts = sum(1 for v in bm.verts if not v.link_faces)
            loose_edges = sum(1 for e in bm.edges if not e.link_faces)
        finally:
            bm.free()

    if not has_uv:
        issues.append("Missing UV map")
    if loose_verts > 0 or loose_edges > 0:
        issues.append(f"Loose geometry ({loose_verts}v / {loose_edges}e)")

    if len(mesh.materials) == 0 or obj.active_material is None:
        issues.append("No active material")
    else:
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or mat.node_tree is None:
                continue
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE':
                    if node.interpolation != 'Closest':
                        issues.append(f"Mat '{mat.name}' uses {node.interpolation} filter")
                    if node.image is None:
                        issues.append(f"Mat '{mat.name}' has empty image node")
                    elif node.image.packed_file is None and not node.image.filepath:
                        issues.append(f"Image '{node.image.name}' unsaved/unpacked")

    if tris > tri_budget:
        issues.append(f"Over tri budget ({tris} > {tri_budget})")

    return {"name": obj.name, "tris": tris, "issues": issues}


def apply_scale_clean(obj):
    """Apply object scale directly to mesh geometry (pure bmesh, works headless)."""
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return False
    sx, sy, sz = obj.scale.x, obj.scale.y, obj.scale.z
    if abs(sx - 1.0) <= 1e-6 and abs(sy - 1.0) <= 1e-6 and abs(sz - 1.0) <= 1e-6:
        return False

    if obj.data.users > 1:
        obj.data = obj.data.copy()

    scale_mat = Matrix.Diagonal((sx, sy, sz, 1.0))
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bmesh.ops.transform(bm, matrix=scale_mat, verts=bm.verts)
        if (sx * sy * sz) < 0.0:
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()

    obj.scale = (1.0, 1.0, 1.0)
    return True


def fix_mesh_geometry(obj):
    """Clean loose geometry, apply scale, and recalculate consistent outward normals."""
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return {"scale_applied": False, "loose_removed": 0, "normals_fixed": False}

    scale_applied = apply_scale_clean(obj)

    if obj.data.users > 1:
        obj.data = obj.data.copy()

    bm = bmesh.new()
    loose_removed = 0
    try:
        bm.from_mesh(obj.data)
        loose_verts = [v for v in bm.verts if not v.link_faces]
        loose_edges = [e for e in bm.edges if not e.link_faces]
        loose_removed = len(loose_verts) + len(loose_edges)
        if loose_edges:
            bmesh.ops.delete(bm, geom=loose_edges, context='EDGES_FACES')
        if loose_verts:
            still_loose = [v for v in bm.verts if v.is_valid and not v.link_faces]
            if still_loose:
                bmesh.ops.delete(bm, geom=still_loose, context='VERTS')

        if len(bm.faces) > 0:
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.loops.layers.uv.verify()
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()

    return {
        "scale_applied": scale_applied,
        "loose_removed": loose_removed,
        "normals_fixed": True,
    }


def snap_object_pivot(obj, mode='BOTTOM_CENTER', move_to_origin=False):
    """Shift mesh origin to Bottom-Center, Bounds Center, or World Origin.

    Preserves visual world placement unless `move_to_origin` is True.
    """
    if obj is None or obj.type != 'MESH' or obj.data is None or len(obj.data.vertices) == 0:
        return False

    if obj.data.users > 1:
        obj.data = obj.data.copy()

    if mode == 'WORLD_ORIGIN':
        mw = obj.matrix_world.copy()
        bm = bmesh.new()
        try:
            bm.from_mesh(obj.data)
            bmesh.ops.transform(bm, matrix=mw, verts=bm.verts)
            bm.to_mesh(obj.data)
            obj.data.update()
        finally:
            bm.free()
        obj.matrix_world = Matrix.Identity(4)
        return True

    # Compute local vertex bounds
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)

    cx = 0.5 * (min_x + max_x)
    cy = 0.5 * (min_y + max_y)
    cz = min_z if mode == 'BOTTOM_CENTER' else 0.5 * (min_z + max_z)

    local_offset = Vector((cx, cy, cz))
    saved_children = []
    if not move_to_origin and obj.children:
        bpy.context.view_layer.update()
        saved_children = [(ch, ch.matrix_world.copy()) for ch in obj.children]

    if local_offset.length_squared > 1e-12:
        shift_mat = Matrix.Translation(-local_offset)
        bm = bmesh.new()
        try:
            bm.from_mesh(obj.data)
            bmesh.ops.transform(bm, matrix=shift_mat, verts=bm.verts)
            bm.to_mesh(obj.data)
            obj.data.update()
        finally:
            bm.free()

        if not move_to_origin:
            # Offset parent-local basis translation so mesh stays in the exact same world spot even when parented
            basis_delta = obj.matrix_basis.to_3x3() @ local_offset
            obj.location = obj.location + basis_delta
            if saved_children:
                bpy.context.view_layer.update()
                for ch, ch_mw in saved_children:
                    ch.matrix_world = ch_mw

    if move_to_origin:
        if obj.parent is not None:
            bpy.context.view_layer.update()
            mw = obj.matrix_world.copy()
            mw.translation = Vector((0.0, 0.0, 0.0))
            obj.matrix_world = mw
        else:
            obj.location = Vector((0.0, 0.0, 0.0))

    return True


def _ensure_object_mode(context):
    if context.mode != 'OBJECT' or (context.active_object is not None and context.active_object.mode != 'OBJECT'):
        bpy.ops.object.mode_set(mode='OBJECT')


class HTX_OT_preflight_check(bpy.types.Operator):
    bl_idname = "halftexel.preflight_check"
    bl_label = "Check Selected Meshes"
    bl_description = "Inspect selected meshes for scale, loose geometry, UVs, filter mode, and tri budget"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        s = context.scene.halftexel
        meshes = [o for o in context.selected_objects if o.type == 'MESH']
        total_tris = 0
        total_issues = 0
        first_issue = ""
        for obj in meshes:
            rep = inspect_mesh_object(obj, tri_budget=s.tri_budget)
            total_tris += rep["tris"]
            total_issues += len(rep["issues"])
            if rep["issues"] and not first_issue:
                first_issue = f"{obj.name}: {rep['issues'][0]}"

        if total_issues == 0:
            msg = f"OK: {len(meshes)} mesh(es), {total_tris} tris, 0 issues"
            s.last_preflight_summary = msg
            self.report({'INFO'}, msg)
        else:
            msg = f"{total_issues} issue(s) across {len(meshes)} mesh(es) ({total_tris} tris) — {first_issue}"
            s.last_preflight_summary = msg
            self.report({'WARNING'}, msg)
        return {'FINISHED'}


class HTX_OT_preflight_autofix(bpy.types.Operator):
    bl_idname = "halftexel.preflight_autofix"
    bl_label = "Auto-Fix Meshes"
    bl_description = "Apply scale, remove loose verts/edges, recalculate outward normals, and verify UV maps"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        _ensure_object_mode(context)
        meshes = [o for o in context.selected_objects if o.type == 'MESH']
        removed_total = 0
        scaled_total = 0
        for obj in meshes:
            res = fix_mesh_geometry(obj)
            removed_total += res["loose_removed"]
            if res["scale_applied"]:
                scaled_total += 1
        msg = f"Fixed {len(meshes)} mesh(es): {scaled_total} scaled, {removed_total} loose geom removed"
        context.scene.halftexel.last_preflight_summary = msg
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class HTX_OT_snap_pivot(bpy.types.Operator):
    bl_idname = "halftexel.snap_pivot"
    bl_label = "Snap Pivot"
    bl_description = "Reposition mesh origin to Bottom-Center, Bounds Center, or World Origin"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        _ensure_object_mode(context)
        s = context.scene.halftexel
        meshes = [o for o in context.selected_objects if o.type == 'MESH']
        count = 0
        for obj in meshes:
            if snap_object_pivot(obj, mode=s.pivot_mode, move_to_origin=s.pivot_move_to_origin):
                count += 1
        self.report({'INFO'}, f"Snapped pivot ({s.pivot_mode}) on {count} mesh(es)")
        return {'FINISHED'}


CLASSES = (
    HTX_OT_preflight_check,
    HTX_OT_preflight_autofix,
    HTX_OT_snap_pivot,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
