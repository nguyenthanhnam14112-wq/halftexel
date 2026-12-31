# HalfTexel

**Interactive 3D-Viewport PSX trim-sheet painter, bleed-guarded trim UVs, Closest-filtered materials, mesh preflight, and packed GLB/FBX export for Blender 4.2 LTS · 4.5 LTS · 5.3+.**

100% pure Python + Blender built-in APIs (`bpy`, `bmesh`, `gpu`, `blf`, `mathutils`, `numpy`). Zero external Python wheels.

---

## What HalfTexel Core Solves

Low-res retro 3D workflows (PS1 / N64 / Quake-era modular kits) break in predictable ways between Blender and game engines:

1. **Slow UV-Editor round-tripping** — HalfTexel includes an **Interactive 3D-Viewport GPU Trim-Sheet Overlay & Click-to-Paint Face Modal** (`gpu.shader.from_builtin('IMAGE' / 'UNIFORM_COLOR')`, DPI-aware `ui_scale`, zero `bgl`, zero `Image.bindcode`): pick/drag grid cells on the overlay and click/drag directly onto 3D mesh faces (`R` rotate, `F`/`V` flip, `Shift+Click` apply to selection).
2. **Trim-sheet seam bleeding vs. sliced 1px borders** — Configurable **Bleed Guard** defaults to **`PSX Nearest (0.02 px)`** (stops float-edge neighbor bleed without slicing 1px borders on `Closest` textures), with 1-click **`Half-Texel (0.5 px)`** for bilinear/mipmapped engines, plus **`Strip Repeat`** projection locking world `Px / Meter` along repeating strips across `0° / 90° / 180° / 270°`.
3. **Blurry textures & broken vertex color export** — Locks `Closest` (`magFilter: 9728`), locks `ShaderNodeMix` (`MULTIPLY`) `Factor = 1.0` so glTF outputs `COLOR_0` (never `COLOR_1`), initializes `FLOAT_COLOR` (`CORNER`) for exact linear-RGB precision, supports 1-bit **Alpha Cutout** (`alphaMode: MASK`), exposes **Backface Culling**, and adds a 1-click **Standard sRGB View** toggle.
4. **Broken transforms, floating pivots & white FBX exports** — One-click preflight inspection (including live Edit Mode checks), auto-fix, parent-safe **Bottom-Center / Bounds Center / World Origin** pivot snapping, and packed `.glb` / embedded `.fbx` export (auto-packing unsaved images even during FBX `Mix`-node bypass).

---

## Installation (Blender 4.2 – 5.3+)

1. Download `halftexel-1.0.0.zip` from Releases (or install from `extensions.blender.org` once listed).
2. In Blender: **Edit → Preferences → Get Extensions → v → Install from Disk...** (or drag and drop the `.zip` into Blender).
3. Open the 3D Viewport sidebar (`N`) → **HalfTexel** tab.

---

## Documentation & Verification

- [Quickstart Guide](docs/QUICKSTART.md)
- [Blender & Engine Compatibility Matrix](docs/COMPATIBILITY_MATRIX.md)
- **Live verified** on **Blender 4.2.9 LTS**, **Blender 4.5.10 LTS**, and **Blender 5.3.1** via official `extension validate` and `tests/test_blender_integration.py` (clean ZIP install, Trim Painter raycast & overlay math, Bleed Guard & `Strip Repeat` UV math, `FLOAT_COLOR` vs `BYTE_COLOR` binary `.glb` & `.fbx` precision, `alphaMode: MASK`, `magFilter: 9728`, `COLOR_0`, auto-pack FBX, exhaustive `Panel.draw()` audit, and clean disable).
- Audited statically via `scripts/ast_audit.py` against Blender 5.0–5.3 API removals and `extensions.blender.org` ToS Section 6 rules.

---

## Repository Structure

```text
packages/halftexel/          # Open-Source Core extension (GPL-3.0-or-later)
docs/                        # Quickstart and compatibility matrix
scripts/                     # Build, AST/ToS audit, and procedural CC0 generators
tests/                       # Pytest pure-Python suite + Blender 4.2/4.5/5.3 integration suite
```

## Licensing

- Add-on source code: **GNU GPL v3.0 or later** (`SPDX:GPL-3.0-or-later`, see [LICENSE](LICENSE)).
- Procedural starter textures, `.gpl` palettes, and sample `.blend` scene: **CC0 1.0 Universal** (see [LICENSE_ASSETS_CC0.txt](LICENSE_ASSETS_CC0.txt)).
- Standalone Godot 4 / Unity helper scripts: **MIT License** (see [LICENSE_SCRIPTS_MIT.txt](LICENSE_SCRIPTS_MIT.txt)).
