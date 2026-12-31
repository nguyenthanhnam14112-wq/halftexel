# SPDX-License-Identifier: GPL-3.0-or-later
"""Single-object packed GLB / FBX exporter with dynamic Blender 4.2-5.3+ kwarg filtering."""

import os
import re
import bpy

from . import material_psx


def sanitize_filename(name):
    """Sanitize a Blender object name for safe cross-platform file output."""
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name.strip())
    return clean.strip(" .") or "mesh_export"


def filter_operator_kwargs(op_callable, kwargs):
    """Filter kwargs dict to properties & valid enum values supported by this Blender build."""
    rna_props = op_callable.get_rna_type().properties
    filtered = {}
    for key, val in kwargs.items():
        prop = rna_props.get(key)
        if prop is None:
            continue
        if prop.type == 'ENUM' and isinstance(val, str):
            valid_ids = {item.identifier for item in prop.enum_items}
            if val not in valid_ids:
                continue
        filtered[key] = val
    return filtered


def pack_object_images(objects):
    """Pack any in-memory/unpacked images referenced by `objects` so exports never turn white."""
    packed_count = 0
    seen = set()
    for obj in objects:
        if obj is None or obj.type != 'MESH':
            continue
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or mat.node_tree is None:
                continue
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image is not None:
                    img = node.image
                    if img in seen:
                        continue
                    seen.add(img)
                    if img.packed_file is None and img.size[0] > 0 and img.size[1] > 0:
                        try:
                            img.pack()
                            packed_count += 1
                        except RuntimeError:
                            # Already packed or unsupported source type; continue safely
                            pass
    return packed_count


def resolve_export_dir(raw_dir):
    """Resolve Blender path (handling unsaved // relative paths safely)."""
    raw = (raw_dir or "").strip()
    if not raw:
        return None, "Export folder is empty"
    if raw.startswith("//") and not bpy.data.filepath:
        return None, "Save the .blend file first or select an absolute Export Folder"
    abs_dir = bpy.path.abspath(raw)
    os.makedirs(abs_dir, exist_ok=True)
    return abs_dir, None


def export_single_object(obj, export_dir, fmt='GLB', pack_images=True):
    """Export a single mesh object as packed GLB or embedded FBX.

    Returns (output_path, warnings_list).
    """
    if obj is None or obj.type != 'MESH':
        raise ValueError("Active object must be a mesh")

    if pack_images:
        pack_object_images([obj])
    _, warnings = material_psx.enforce_gltf_safe_materials([obj])

    base_name = sanitize_filename(obj.name)
    ext = ".glb" if fmt == 'GLB' else ".fbx"
    out_path = os.path.join(export_dir, base_name + ext)

    view_layer = bpy.context.view_layer
    prev_active = view_layer.objects.active
    prev_selected = list(bpy.context.selected_objects)
    prev_mode = prev_active.mode if prev_active is not None else 'OBJECT'

    try:
        if prev_active is not None and prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        for o in bpy.context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        view_layer.objects.active = obj

        if fmt == 'GLB':
            raw_kwargs = {
                "filepath": out_path,
                "export_format": 'GLB',
                "use_selection": True,
                "export_texcoords": True,
                "export_normals": True,
                "export_materials": 'EXPORT',
                "export_image_format": 'AUTO',
                "export_vertex_color": 'MATERIAL',
                "export_yup": True,
                "export_apply": True,
            }
            safe_kwargs = filter_operator_kwargs(bpy.ops.export_scene.gltf, raw_kwargs)
            bpy.ops.export_scene.gltf(**safe_kwargs)
        else:
            raw_kwargs = {
                "filepath": out_path,
                "use_selection": True,
                "path_mode": 'COPY',
                "embed_textures": True,
                "colors_type": 'SRGB',
                "mesh_smooth_type": 'FACE',
                "use_mesh_modifiers": True,
                "axis_forward": '-Z',
                "axis_up": 'Y',
            }
            safe_kwargs = filter_operator_kwargs(bpy.ops.export_scene.fbx, raw_kwargs)
            with material_psx.temporary_fbx_direct_base_color([obj]):
                bpy.ops.export_scene.fbx(**safe_kwargs)
    finally:
        for o in bpy.context.selected_objects:
            o.select_set(False)
        for o in prev_selected:
            if o.name in bpy.data.objects:
                o.select_set(True)
        if prev_active is not None and prev_active.name in bpy.data.objects:
            view_layer.objects.active = prev_active
            if prev_mode != 'OBJECT':
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except RuntimeError:
                    pass

    return out_path, warnings


class HTX_OT_export_single(bpy.types.Operator):
    bl_idname = "halftexel.export_single"
    bl_label = "Export Active Mesh"
    bl_description = "Export active mesh object as packed GLB or embedded FBX with verified textures"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == 'MESH'

    def execute(self, context):
        s = context.scene.halftexel
        abs_dir, err = resolve_export_dir(s.export_dir)
        if err:
            self.report({'ERROR'}, err)
            return {'CANCELLED'}

        try:
            out_path, warnings = export_single_object(
                context.active_object,
                export_dir=abs_dir,
                fmt=s.export_format,
                pack_images=s.export_pack_images,
            )
        except Exception as exc:
            self.report({'ERROR'}, f"Export failed: {exc}")
            return {'CANCELLED'}

        for w in warnings:
            self.report({'WARNING'}, w)
        self.report({'INFO'}, f"Exported: {out_path}")
        return {'FINISHED'}


CLASSES = (HTX_OT_export_single,)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
