# HalfTexel & HalfTexel Studio — Quickstart Guide

## 1. Installation (Blender 4.2 LTS · 4.5 LTS · 5.3+)

Both **HalfTexel** (Open-Source Core) and **HalfTexel Studio** use Blender's native 4.2+ Extension format (`blender_manifest.toml`) with **zero external Python wheels** (100% pure Python + Blender built-in `gpu`, `blf`, `numpy`, `bmesh`, `mathutils`).

1. Open Blender 4.2 LTS, 4.5 LTS, or 5.3+.
2. Go to **Edit → Preferences → Get Extensions** (or drag and drop the `.zip` straight into the Blender window).
3. Click the **v** menu at the top right of the Extensions panel → **Install from Disk...**.
4. Select `halftexel-1.0.0.zip` (Core) or `halftexel_studio-1.0.0.zip` (Studio).
5. Open the 3D Viewport sidebar (`N` key) and click the **HalfTexel** or **HalfTexel Studio** tab.

> Note: Core (`halftexel`) and Studio (`halftexel_studio`) use separate operator/property namespaces so enabling both will not collide, though disabling Core once Studio is installed keeps the N-panel uncluttered.

---

## 2. Core Workflow (HalfTexel Core & Studio)

### Step A — Create a PSX Material (`Closest` + `COLOR_0` Lock)
1. Select your mesh(es) and open **PSX Material**.
2. Click **Create / Update PSX Material**.
3. Open a trim-sheet image (such as `trim_corridor_concrete_256.png` or `psx_rusted_grates_alpha_256.png`) inside the material's Image Texture node.
4. Notice:
   - Texture interpolation is set to **Closest** (exports as `magFilter: 9728` in glTF).
   - `ShaderNodeMix` (`MULTIPLY`) has `Factor` hard-locked to `1.0` so Blender's glTF exporter maps your vertex-color AO cleanly to **`COLOR_0`** instead of `COLOR_1`.
   - Enable **Alpha Cutout** (`> 0.5`) for grates, fences, chains, and foliage (`alphaMode: MASK` in glTF); toggle **Backface Culling** off for two-sided alpha cutouts.
   - If your scene uses **AgX**, click **Use Standard sRGB View** to stop desaturated retro colors.

### Step B — Interactive 3D-Viewport Trim Painter & Trim-Sheet UVs
1. Click **Trim Painter (3D Overlay)** in the N-panel (works in both **Edit Mode** and **Object Mode**).
2. **Pick or drag cells** directly on the floating GPU trim-sheet overlay (dragging selects multi-cell `Span X × Span Y` regions).
3. **Click or drag across 3D mesh faces** in the viewport to paint trim UVs live via raycast:
   - `R` / `Shift+R`: Rotate `0° / 90° / 180° / 270°` (updates last painted face live)
   - `F` / `V`: Flip U / Flip V (updates live)
   - `Arrow Keys`: Nudge grid cell live
   - `Shift+Click`: Apply active trim cell to all currently selected faces/meshes
   - `Middle Mouse / Scroll`: Orbit, pan, zoom normally while painting
   - `RMB / ESC / Enter / Space`: Finish and exit cleanly
4. Choose your **Bleed Guard**:
   - **`PSX Nearest (0.02 px)`** *(Default)*: tiny float guard that stops neighbor-tile bleed while keeping full 1px pixel borders intact on `Closest`/`Point` textures.
   - **`Half-Texel (0.5 px)`**: insets onto texel centers for bilinear or mipmapped engines.
   - **`None (0.0 px)`** or **`Custom (px)`**.
5. Choose **Projection**: **`Fit Face`**, **`Strip Repeat`** (locks exact world `Px / Meter` along the repeating strip axis while clamping strip thickness strictly inside bleed-guard bounds — even when rotated 90°/270°), or **`Texel Density`**.

### Step C — Preflight & Bottom-Center Pivot
1. Click **Check** to inspect unapplied/negative scale, loose geometry (works live in Edit Mode too), missing UVs, filter mode, unpacked images, and triangle budget.
2. Click **Auto-Fix** to apply scale, delete loose vertices/edges, and recalculate consistent outward normals.
3. Choose **Bottom Center** under Pivot Target and click **Snap Pivot** so props rest cleanly on floors in-engine (preserves world position on rotated/parented hierarchies).

---

## 3. Studio Workflow (HalfTexel Studio)

### Vectorized Pure-NumPy PSX Texture Lab (0 External Wheels)
- Convert high-res photos or sheets inside Blender with zero external packages:
  - **Downscale**: `64 / 128 / 256 / 512 / Custom` via `Box Area` or `Nearest`.
  - **5 Dither Patterns**: **`Bayer 4×4`** (zero-mean PS1 classic), **`Bayer 2×2`**, **`Bayer 8×8`**, **`Interleaved Gradient Noise (IGN)`**, or **`None`**.
  - **15-bit RGB555 + Palette Quantizer**: 5 built-in retro palettes (`PSX Corridor 32`, `Silent Fog 24`, `Industrial Rust 32`, `CRT Arcade 32`, `Handheld 16`) or external `.gpl`, `.pal`, `.hex` files via perceptual Redmean distance.
  - **UV-Seam Edge Dilation**: rasterizes active mesh UV islands and bleeds border pixels into unused gutters.

### Instant CPU BVHTree Vertex-Color AO & Directional Skylight
- Zero Cycles wait time — raycasts on CPU via `BVHTree` (~123 ms on the 43-mesh, 1,496-corner corridor demo).
- Defaults to **`FLOAT_COLOR`** (`CORNER` domain, verified `0.0000` linear-RGB error on `.glb` `MATERIAL` & `ACTIVE` and exact sRGB on `.fbx` `colors_type='SRGB'`), with optional `BYTE_COLOR` legacy mode.
- Choose **Hard Face Corners** (crisp 90° PS1 creases) or **Smooth Vertices** (Gouraud shading), 4 curated presets, shadow/lit tint, and optional 15-bit RGB555 vertex quantization.

### Automatic Colliders + 1-Click Batch Engine Export
1. Select your target engine (**Godot 4**, **Unreal Engine 5**, or **Unity**).
2. Select props and click **Generate** under Collision Generator:
   - **Godot 4**: `<Name>-convcolonly` / `<Name>-colonly` / `-col` / `-convcol`.
   - **Unreal Engine 5**: `UCX_<Name>_01` (convex) or `UBX_<Name>_01` (box) sibling hulls.
   - **Unity**: `<Name>_Collider`, `<Name>_TrimeshCollider`, or `<Name>_BoxCollider`.
3. Choose **Keep Separate Meshes** (exports each prop + owned collider to its own file, optionally zeroing world location during export and restoring afterward), **Single Combined File**, or **Per Collection**.
4. Unsaved/in-memory images are auto-packed before both GLB and FBX exports so exported meshes never turn white.

---

## 4. Engine Import Setup

### Godot 4.2+ (`.glb`)
1. Copy `retro_post_import.gd` into your Godot project (e.g., `res://addons/halftexel/retro_post_import.gd`).
2. Select the imported `.glb` → **Import** tab → set **Import Script → Path** to `retro_post_import.gd` → click **Reimport**.
3. Result: Crisp `TEXTURE_FILTER_NEAREST`, `vertex_color_use_as_albedo = true` (`COLOR_0`), 1-bit `alphaMode: MASK` cutouts, and automatic `StaticBody3D` collision shapes.

### Unreal Engine 5 (`.fbx`)
1. Keep **Format = FBX** when exporting UE5 meshes with `UCX_` / `UBX_` colliders (Unreal's Interchange glTF importer ignores `UCX_` prefixes; HalfTexel Studio warns if `.glb` is chosen).
2. In Unreal import dialog: **Auto Generate Collision = OFF**, **Vertex Color Import Option = Replace**, texture **Filter = Nearest**.

### Unity (`.fbx` or `.glb`)
1. Copy `RetroColliderImporter.cs` into `Assets/Editor/RetroColliderImporter.cs`.
2. Drop exported `.fbx` / `.glb` files and textures into `Assets/` for automatic `MeshCollider` / `BoxCollider` setup and `FilterMode.Point` textures.
