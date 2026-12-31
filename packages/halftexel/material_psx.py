# SPDX-License-Identifier: GPL-3.0-or-later
"""PSX Nearest-Neighbor Material builder & glTF COLOR_0 Factor=1.0 lock.

Compatible with Blender 4.2 through 5.3+.
"""

from contextlib import contextmanager
import os
import bpy


def _find_rgba_socket(sockets, name):
    """Find an RGBA socket by name across Blender 4.2 - 5.3+."""
    for sock in sockets:
        if sock.name == name and sock.type == 'RGBA':
            return sock
    for sock in sockets:
        if sock.name == name:
            return sock
    return None


def _extract_existing_image(mat):
    """Return the first assigned Image from an existing material node tree, if any."""
    if mat is None or mat.node_tree is None:
        return None
    for node in mat.node_tree.nodes:
        if node.type == 'TEX_IMAGE' and node.image is not None:
            return node.image
    return None


def ensure_psx_material(
    mat_name="PSX_Trim_Mat",
    image=None,
    vcol_name="Col",
    use_backface_culling=True,
    use_alpha_clip=False,
    wire_vertex_color=True,
    reuse_existing=True,
):
    """Create or update a PSX Closest-filtered material with glTF-safe COLOR_0 wiring.

    When `wire_vertex_color` is True, wires:
      TexImage(Closest) * VertexColor(vcol_name) via ShaderNodeMix(RGBA, MULTIPLY, Factor=1.0)
      -> Principled BSDF Base Color (Roughness=1.0, Specular IOR Level=0.0).

    Factor is strictly hard-locked to 1.0 so Blender's glTF 2.0 exporter maps the
    attribute to COLOR_0 instead of COLOR_1.
    """
    mat = bpy.data.materials.get(mat_name) if reuse_existing else None
    if mat is None:
        mat = bpy.data.materials.new(name=mat_name)

    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True

    if image is None:
        image = _extract_existing_image(mat)

    mat.use_backface_culling = bool(use_backface_culling)

    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    nodes.clear()

    out_node = nodes.new('ShaderNodeOutputMaterial')
    out_node.location = (520, 0)

    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (220, 0)
    if 'Roughness' in bsdf.inputs:
        bsdf.inputs['Roughness'].default_value = 1.0
    if 'Metallic' in bsdf.inputs:
        bsdf.inputs['Metallic'].default_value = 0.0
    if 'Specular IOR Level' in bsdf.inputs:
        bsdf.inputs['Specular IOR Level'].default_value = 0.0
    elif 'Specular' in bsdf.inputs:
        bsdf.inputs['Specular'].default_value = 0.0
    links.new(bsdf.outputs['BSDF'], out_node.inputs['Surface'])

    tex_node = nodes.new('ShaderNodeTexImage')
    tex_node.name = "HTX_BaseTexture"
    tex_node.label = "PSX Trim Texture"
    tex_node.location = (-380, 120)
    tex_node.interpolation = 'Closest'
    tex_node.extension = 'REPEAT'
    if image is not None:
        tex_node.image = image

    if wire_vertex_color:
        vcol_node = nodes.new('ShaderNodeVertexColor')
        vcol_node.name = "HTX_VertexColor"
        vcol_node.label = "PSX Vertex AO"
        vcol_node.location = (-380, -180)
        vcol_node.layer_name = vcol_name

        mix_node = nodes.new('ShaderNodeMix')
        mix_node.name = "HTX_ColorMultiply"
        mix_node.label = "Multiply AO (Factor Locked 1.0)"
        mix_node.location = (-60, 40)
        mix_node.data_type = 'RGBA'
        mix_node.blend_type = 'MULTIPLY'
        mix_node.clamp_factor = True
        mix_node.clamp_result = False
        # CRITICAL: Hard-lock Factor = 1.0 so glTF exports COLOR_0 (never COLOR_1)
        mix_node.inputs[0].default_value = 1.0

        sock_a = _find_rgba_socket(mix_node.inputs, "A")
        sock_b = _find_rgba_socket(mix_node.inputs, "B")
        sock_res = _find_rgba_socket(mix_node.outputs, "Result")

        links.new(tex_node.outputs['Color'], sock_a)
        links.new(vcol_node.outputs['Color'], sock_b)
        links.new(sock_res, bsdf.inputs['Base Color'])
    else:
        links.new(tex_node.outputs['Color'], bsdf.inputs['Base Color'])

    if use_alpha_clip and 'Alpha' in bsdf.inputs:
        math_node = nodes.new('ShaderNodeMath')
        math_node.name = "HTX_AlphaClip"
        math_node.operation = 'GREATER_THAN'
        math_node.location = (-60, -220)
        math_node.inputs[1].default_value = 0.5
        links.new(tex_node.outputs['Alpha'], math_node.inputs[0])
        links.new(math_node.outputs['Value'], bsdf.inputs['Alpha'])

    return mat


def enforce_gltf_safe_materials(objects):
    """Audit and lock Factor=1.0 + Closest filtering on materials of `objects`.

    Returns (materials_updated, warnings_list).
    """
    seen = set()
    updated = 0
    warnings = []
    for obj in objects:
        if obj is None or obj.type != 'MESH':
            continue
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or mat in seen or mat.node_tree is None:
                continue
            seen.add(mat)
            changed = False
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.interpolation != 'Closest':
                    node.interpolation = 'Closest'
                    changed = True
                if node.type == 'MIX' and getattr(node, "data_type", "") == 'RGBA':
                    if node.blend_type == 'MULTIPLY':
                        fac_sock = node.inputs[0]
                        if not fac_sock.is_linked and abs(fac_sock.default_value - 1.0) > 1e-5:
                            fac_sock.default_value = 1.0
                            changed = True
                            warnings.append(
                                f"Locked Mix Factor=1.0 on '{mat.name}' to keep glTF COLOR_0"
                            )
            if changed:
                updated += 1
    return updated, warnings


def ensure_default_white_vcol(mesh, vcol_name="Col", color_type='FLOAT_COLOR'):
    """Ensure mesh has a CORNER color attribute initialized to white if missing.

    Defaults to FLOAT_COLOR for exact linear-RGB precision across glTF (MATERIAL & ACTIVE)
    and FBX (SRGB) exports on Blender 4.2 - 5.3+.
    """
    attr = mesh.color_attributes.get(vcol_name)
    if attr is None:
        attr = mesh.color_attributes.new(name=vcol_name, type=color_type, domain='CORNER')
        n = len(attr.data)
        if n > 0:
            attr.data.foreach_set("color", [1.0, 1.0, 1.0, 1.0] * n)
    mesh.color_attributes.active_color = attr
    return attr


def _find_mix_source_tex_node(mix_node):
    """Return the ShaderNodeTexImage feeding a Multiply Mix node's RGBA inputs, if any."""
    if mix_node is None or mix_node.type != 'MIX' or getattr(mix_node, "data_type", "") != 'RGBA':
        return None
    for sock_name in ("A", "B"):
        sock = _find_rgba_socket(mix_node.inputs, sock_name)
        if sock is not None and sock.is_linked:
            from_node = sock.links[0].from_node
            if from_node is not None and from_node.type == 'TEX_IMAGE' and from_node.image is not None:
                return from_node
    return None


def _ensure_image_packed_for_fbx(img):
    """Auto-pack unsaved, in-memory, or missing-filepath images so FBX never raises [Errno 2]."""
    if img is None or img.packed_file is not None:
        return False
    if img.size[0] <= 0 or img.size[1] <= 0:
        return False
    raw_fp = (img.filepath or "").strip()
    abs_fp = bpy.path.abspath(raw_fp) if raw_fp else ""
    if not raw_fp or not os.path.isfile(abs_fp):
        try:
            img.pack()
            return True
        except RuntimeError:
            pass
    return False


@contextmanager
def temporary_fbx_direct_base_color(objects):
    """Temporarily bypass Mix(RGBA, MULTIPLY) -> BSDF Base Color during FBX export.

    Also auto-packs unsaved/in-memory/missing-filepath images so io_scene_fbx never
    fails with [Errno 2] or drops textures when export_pack_images=False.
    Blender's io_scene_fbx (PrincipledBSDFWrapper) only exports/embeds base_color_texture
    when ShaderNodeTexImage links directly into Principled BSDF Base Color; any intermediate
    ShaderNodeMix causes FBX exports to silently drop the texture (white mesh in UE5/Unity).
    FBX exports vertex colors directly from mesh.color_attributes (colors_type='SRGB'),
    so temporarily linking TexImage -> Base Color preserves BOTH embedded textures and VCols.
    """
    saved_links = []
    seen_mats = set()
    try:
        for obj in objects:
            if obj is None or obj.type != 'MESH':
                continue
            for slot in obj.material_slots:
                mat = slot.material
                if mat is None or mat in seen_mats or mat.node_tree is None:
                    continue
                seen_mats.add(mat)
                nt = mat.node_tree
                for node in nt.nodes:
                    if node.type == 'TEX_IMAGE' and node.image is not None:
                        _ensure_image_packed_for_fbx(node.image)
                bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
                if bsdf is None or 'Base Color' not in bsdf.inputs:
                    continue
                base_sock = bsdf.inputs['Base Color']
                if not base_sock.is_linked:
                    continue
                orig_link = base_sock.links[0]
                orig_from_sock = orig_link.from_socket
                tex_node = _find_mix_source_tex_node(orig_link.from_node)
                if tex_node is None:
                    continue
                saved_links.append((nt, base_sock, orig_from_sock))
                for lk in list(base_sock.links):
                    nt.links.remove(lk)
                nt.links.new(tex_node.outputs['Color'], base_sock)
        yield
    finally:
        for nt, base_sock, orig_from_sock in saved_links:
            for lk in list(base_sock.links):
                nt.links.remove(lk)
            nt.links.new(orig_from_sock, base_sock)


class HTX_OT_setup_psx_material(bpy.types.Operator):
    bl_idname = "halftexel.setup_psx_material"
    bl_label = "Create / Update PSX Material"
    bl_description = "Configure a Closest-filtered PSX material with glTF-safe COLOR_0 multiply and backface culling"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(o.type == 'MESH' for o in context.selected_objects) or (
            context.active_object is not None and context.active_object.type == 'MESH'
        )

    def execute(self, context):
        s = context.scene.halftexel
        targets = [o for o in context.selected_objects if o.type == 'MESH']
        if not targets and context.active_object and context.active_object.type == 'MESH':
            targets = [context.active_object]

        existing_img = None
        for obj in targets:
            existing_img = _extract_existing_image(obj.active_material)
            if existing_img is not None:
                break

        mat = ensure_psx_material(
            mat_name=s.mat_name.strip() or "PSX_Trim_Mat",
            image=existing_img,
            vcol_name=s.vcol_name.strip() or "Col",
            use_backface_culling=s.use_backface_culling,
            use_alpha_clip=s.use_alpha_clip,
            wire_vertex_color=s.wire_vertex_color,
            reuse_existing=True,
        )

        prev_active = context.active_object
        prev_mode = prev_active.mode if prev_active is not None else 'OBJECT'
        switched_mode = False
        try:
            if prev_active is not None and prev_mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
                switched_mode = True

            for obj in targets:
                if s.wire_vertex_color:
                    ensure_default_white_vcol(obj.data, s.vcol_name.strip() or "Col")
                if len(obj.data.materials) == 0:
                    obj.data.materials.append(mat)
                else:
                    obj.active_material = mat
        finally:
            if switched_mode and prev_active is not None and prev_active.name in bpy.data.objects:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except RuntimeError:
                    pass

        self.report({'INFO'}, f"Assigned PSX material '{mat.name}' to {len(targets)} mesh(es)")
        return {'FINISHED'}


class HTX_OT_set_standard_view(bpy.types.Operator):
    bl_idname = "halftexel.set_standard_view"
    bl_label = "Use Standard sRGB View"
    bl_description = "Switch Color Management from AgX/Filmic to Standard for faithful retro pixel colors"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        vs = context.scene.view_settings
        vs.view_transform = 'Standard'
        vs.look = 'None'
        self.report({'INFO'}, "View Transform set to Standard sRGB")
        return {'FINISHED'}


CLASSES = (
    HTX_OT_setup_psx_material,
    HTX_OT_set_standard_view,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
