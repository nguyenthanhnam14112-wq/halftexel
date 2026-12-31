# HalfTexel Compatibility Matrix

## Blender Versions

| Blender Version | Core (`halftexel`) | Studio (`halftexel_studio`) | Verification Status |
| :--- | :--- | :--- | :--- |
| **Blender 4.2.9 LTS** | Supported (`blender_version_min = "4.2.0"`) | Supported | **Live Verified** via official `extension validate` + full automated headless integration suite |
| **Blender 4.5.10 LTS** | Supported | Supported | **Live Verified** via official `extension validate` + full automated headless integration suite |
| **Blender 5.3.1 (5.x)** | Supported | Supported | **Live Verified** via official `extension validate` + full automated headless integration suite + static AST audit (zero `BMLoopUV.select`, zero `bgl`, zero `scene.node_tree`, zero `Image.bindcode`, zero dict-access `bpy.props`, zero `template_palette(color=...)`, version-guarded `mat.use_nodes`, dynamic exporter kwargs filtering) |

## Vertex Color Precision Matrix (Empirically Verified on 4.2.9, 4.5.10 & 5.3.1)

| Color Attribute Type | `.glb` (`MATERIAL`) Linear Error | `.glb` (`ACTIVE`) Linear Error | `.fbx` (`colors_type='SRGB'`) | Recommendation |
| :--- | :---: | :---: | :---: | :--- |
| **`FLOAT_COLOR` (`CORNER`)** | `0.000000` (exact 32-bit float) | `0.000000` (4.2/4.5) / `0.000008` (5.3 `USHORT`) | Exact 8-bit sRGB match | **Default** in HalfTexel & Studio |
| **`BYTE_COLOR` (`CORNER`)** | `~0.0029` (8-bit sRGB rounding) | `~0.0029` | Exact 8-bit sRGB match | Optional legacy mode |

## Engine Export Targets

| Engine | Default Format | Vertex Color (`COLOR_0`) | Nearest Texture Filter | Auto Collision | Bundled Helper Script |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Godot 4.2+** | `.glb` (Packed PNG) | Verified `COLOR_0` (`FLOAT_COLOR` exact) | `magFilter: 9728` in GLB + post-import script | `-convcolonly`, `-colonly`, `-convcol`, `-col` | `retro_post_import.gd` (MIT) |
| **Unreal Engine 5** | `.fbx` (Embedded) | `colors_type='SRGB'` (auto-packs unsaved PNGs) | Set `Nearest` in UE Texture Editor | `UCX_<Name>_01`, `UBX_<Name>_01` (warns if `.glb` chosen) | None required (native FBX `UCX_`) |
| **Unity 2021.3+ / 6** | `.fbx` / `.glb` | `colors_type='SRGB'` / `COLOR_0` | `FilterMode.Point` via importer script | `<Name>_Collider`, `_TrimeshCollider`, `_BoxCollider` | `RetroColliderImporter.cs` (MIT) |

## Python Dependencies
- **0 external packages required inside Blender.** Uses strictly `bpy`, `bmesh`, `blf`, `gpu`, `gpu_extras`, `bpy_extras`, `mathutils`, Blender's bundled `numpy`, and Python standard library (`json`, `math`, `os`, `re`, `shutil`, `time`).
