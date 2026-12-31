# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-Python pytest suite for HalfTexel & HalfTexel Studio."""

import os
import sys
import zipfile
import numpy as np
import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "packages"))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import ast_audit
from halftexel_studio import palettes, texture_lab


class TestPalettes:
    def test_builtin_palettes_valid_range(self):
        assert len(palettes.BUILTIN_PALETTES) >= 5
        for key in palettes.BUILTIN_PALETTES:
            arr = palettes.get_builtin_palette_float(key)
            assert arr.dtype == np.float32
            assert arr.ndim == 2 and arr.shape[1] == 3
            assert arr.shape[0] >= 16
            assert arr.min() >= 0.0 and arr.max() <= 1.0

    def test_parse_gpl_pal_hex(self, tmp_path):
        gpl = tmp_path / "test.gpl"
        gpl.write_text(
            "GIMP Palette\nName: Test\nColumns: 4\n# comment\n0 0 0\tBlack\n255 128 64 Orange\n999 0 0 Invalid\n",
            encoding="utf-8",
        )
        arr = palettes.load_palette_file(str(gpl))
        assert arr.shape == (2, 3)
        np.testing.assert_allclose(arr[1], [1.0, 128 / 255.0, 64 / 255.0], atol=1e-5)

        pal = tmp_path / "test.pal"
        pal.write_text("JASC-PAL\n0100\n2\n10 20 30\n200 210 220\n", encoding="utf-8")
        arr2 = palettes.load_palette_file(str(pal))
        assert arr2.shape == (2, 3)
        np.testing.assert_allclose(arr2[0], [10 / 255.0, 20 / 255.0, 30 / 255.0], atol=1e-5)

        hx = tmp_path / "test.hex"
        hx.write_text("; comment\n#ff0080\n00ff40\n", encoding="utf-8")
        arr3 = palettes.load_palette_file(str(hx))
        assert arr3.shape == (2, 3)
        np.testing.assert_allclose(arr3[0], [1.0, 0.0, 128 / 255.0], atol=1e-5)

    def test_empty_and_missing_palette_raises(self, tmp_path):
        empty = tmp_path / "empty.gpl"
        empty.write_text("GIMP Palette\n# no colors\n", encoding="utf-8")
        with pytest.raises(ValueError):
            palettes.load_palette_file(str(empty))
        with pytest.raises(FileNotFoundError):
            palettes.load_palette_file(str(tmp_path / "does_not_exist.gpl"))


class TestTextureLabNumPy:
    def test_downscale_box_and_nearest(self):
        # 4x4 checkerboard -> 2x2 BOX averages to 0.5, NEAREST stays 0 or 1
        img = np.zeros((4, 4, 4), dtype=np.float32)
        img[:, :, 3] = 1.0
        img[0::2, 0::2, :3] = 1.0
        img[1::2, 1::2, :3] = 1.0

        box = texture_lab.downscale_rgba(img, 2, 2, method='BOX')
        assert box.shape == (2, 2, 4)
        np.testing.assert_allclose(box[:, :, :3], 0.5, atol=1e-5)

        near = texture_lab.downscale_rgba(img, 2, 2, method='NEAREST')
        assert near.shape == (2, 2, 4)
        assert set(np.unique(near[:, :, 0]).tolist()).issubset({0.0, 1.0})

        # Edge case: 1x1 target
        tiny = texture_lab.downscale_rgba(img, 1, 1, method='BOX')
        assert tiny.shape == (1, 1, 4)
        np.testing.assert_allclose(tiny[0, 0, :3], 0.5, atol=1e-5)

    def test_rgb555_quantization_and_bayer_dither(self):
        grad = np.linspace(0.0, 1.0, 64, dtype=np.float32)[None, :, None]
        rgb = np.repeat(np.repeat(grad, 16, axis=0), 3, axis=2)

        q_plain = texture_lab.quantize_rgb555(rgb, dither_strength=0.0)
        q_dith = texture_lab.quantize_rgb555(rgb, dither_strength=0.8)

        # Every output level must be an exact multiple of 1/31
        for arr in (q_plain, q_dith):
            steps = arr * 31.0
            np.testing.assert_allclose(steps, np.round(steps), atol=1e-4)
            assert arr.min() >= 0.0 and arr.max() <= 1.0

        # Bayer dither should introduce spatial pattern across rows (plain gradient is identical across rows)
        assert np.allclose(q_plain[0], q_plain[1])
        assert not np.allclose(q_dith[0], q_dith[1])

    def test_all_vectorized_dither_modes(self):
        # Verify exact zero-mean Bayer matrices and range bounds for all 5 modes
        for mat in (texture_lab.BAYER_2X2, texture_lab.BAYER_4X4, texture_lab.BAYER_8X8):
            assert abs(float(mat.mean())) < 1e-6, f"Bayer matrix not zero-mean: {mat.mean()}"
            assert float(mat.min()) > -0.5 and float(mat.max()) < 0.5

        grad = np.linspace(0.05, 0.95, 64, dtype=np.float32)[None, :, None]
        rgb = np.repeat(np.repeat(grad, 32, axis=0), 3, axis=2)

        q_none = texture_lab.quantize_rgb555(rgb, dither_strength=0.8, dither_mode='NONE')
        q_zero = texture_lab.quantize_rgb555(rgb, dither_strength=0.0, dither_mode='BAYER_4X4')
        np.testing.assert_array_equal(q_none, q_zero)

        outputs = {}
        for mode in ('BAYER_2X2', 'BAYER_4X4', 'BAYER_8X8', 'IGN'):
            field = texture_lab.generate_dither_field(32, 64, mode=mode)
            assert field.shape == (32, 64) and field.dtype == np.float32
            assert float(field.min()) >= -0.5 and float(field.max()) <= 0.5
            q = texture_lab.quantize_rgb555(rgb, dither_strength=0.8, dither_mode=mode)
            steps = q * 31.0
            np.testing.assert_allclose(steps, np.round(steps), atol=1e-4)
            assert not np.allclose(q, q_none), f"{mode} had no dithering effect"
            outputs[mode] = q

        # Distinct patterns should produce distinct quantized outputs
        assert not np.allclose(outputs['BAYER_2X2'], outputs['BAYER_4X4'])
        assert not np.allclose(outputs['BAYER_4X4'], outputs['BAYER_8X8'])
        assert not np.allclose(outputs['BAYER_4X4'], outputs['IGN'])

        with pytest.raises(ValueError):
            texture_lab.generate_dither_field(8, 8, mode='INVALID_PATTERN')

    def test_palette_quantization_strict_membership(self):
        pal = palettes.get_builtin_palette_float('HANDHELD_16')
        rng = np.random.default_rng(42)
        rgb = rng.random((32, 32, 3), dtype=np.float32)

        out = texture_lab.quantize_to_palette(rgb, pal, dither_strength=0.4)
        assert out.shape == (32, 32, 3)

        # Verify every single output pixel exactly matches a palette entry
        pal_set = {tuple(np.round(c * 255).astype(int)) for c in pal}
        out_set = {tuple(np.round(c * 255).astype(int)) for c in out.reshape(-1, 3)}
        assert out_set.issubset(pal_set)

        # Empty palette must raise ValueError
        with pytest.raises(ValueError):
            texture_lab.quantize_to_palette(rgb, np.zeros((0, 3), dtype=np.float32))

    def test_uv_rasterize_and_gutter_dilation(self):
        # Single quad covering central UV [0.25..0.75] x [0.25..0.75] on 32x32 texture
        tris = [
            ((0.25, 0.25), (0.75, 0.25), (0.75, 0.75)),
            ((0.25, 0.25), (0.75, 0.75), (0.25, 0.75)),
        ]
        mask = texture_lab.rasterize_uv_triangles_mask(tris, 32, 32)
        assert mask[16, 16] is np.bool_(True)
        assert mask[2, 2] is np.bool_(False)

        # Fill island with bright red, gutter with pure black transparent
        rgba = np.zeros((32, 32, 4), dtype=np.float32)
        rgba[mask] = (0.9, 0.2, 0.1, 1.0)

        dilated = texture_lab.dilate_rgba_gutter(rgba, mask, iterations=3)
        # Gutter pixels within 3px of island border (rows 5..7, cols 8..23) must now be red, NOT black!
        np.testing.assert_allclose(dilated[6, 16, :3], [0.9, 0.2, 0.1], atol=1e-4)
        assert dilated[6, 16, 3] == 1.0
        # Original island interior strictly preserved
        np.testing.assert_allclose(dilated[16, 16], [0.9, 0.2, 0.1, 1.0], atol=1e-5)
        # Far outside (beyond 3px) remains untouched black
        np.testing.assert_allclose(dilated[0, 0, :3], [0.0, 0.0, 0.0], atol=1e-5)

        # Edge cases: iterations=0 and degenerate zero-area UV triangle
        unchanged = texture_lab.dilate_rgba_gutter(rgba, mask, iterations=0)
        np.testing.assert_array_equal(unchanged, rgba)
        degen = texture_lab.rasterize_uv_triangles_mask([((0.5, 0.5), (0.5, 0.5), (0.5, 0.5))], 16, 16)
        assert degen.any()

    def test_alpha_gutter_dilation_preserves_1bit_alpha_cutouts(self):
        from PIL import Image

        grate_path = os.path.join(REPO_ROOT, "assets_pack", "textures", "psx_rusted_grates_alpha_256.png")
        rgba = np.asarray(Image.open(grate_path).convert("RGBA"), dtype=np.float32) / 255.0
        trans_before = (rgba[:, :, 3] < 0.5)
        out = texture_lab.process_psx_rgba(
            rgba,
            target_w=256,
            target_h=256,
            use_rgb555=True,
            dither_strength=0.0,
            dilation_px=3,
            valid_mask=None,
        )
        trans_after = (out[:, :, 3] < 0.5)
        assert np.array_equal(trans_before, trans_after), (
            f"ALPHA gutter dilation corrupted transparent cutout mask: "
            f"{trans_before.mean():.4f} -> {trans_after.mean():.4f}"
        )


class TestAuditAndReleaseArtifacts:
    def test_ast_and_tos_audit_zero_errors(self):
        errors = ast_audit.run_full_audit()
        assert errors == [], f"AST/ToS errors found: {errors}"

    def test_release_zips_and_cc0_assets_exist(self):
        from PIL import Image

        dist = os.path.join(REPO_ROOT, "dist")
        expected_zips = [
            "halftexel-1.0.0.zip",
            "halftexel_studio-1.0.0.zip",
            "HalfTexel_Free_Demo_v1.0.0.zip",
            "HalfTexel_Studio_Bundle_v1.0.0.zip",
            "HalfTexel_WebGL_Embed_v1.0.0.zip",
        ]
        for zname in expected_zips:
            zp = os.path.join(dist, zname)
            assert os.path.isfile(zp), f"Missing release archive: {zp}"
            with zipfile.ZipFile(zp, "r") as zf:
                assert zf.testzip() is None
                names = zf.namelist()
                assert len(names) >= 1
                assert not any("__pycache__" in n or n.endswith(".pyc") for n in names)

        # Verify WebGL embed ZIP contains index.html at root and is 100% offline / zero-CDN
        with zipfile.ZipFile(os.path.join(dist, "HalfTexel_WebGL_Embed_v1.0.0.zip"), "r") as zf:
            assert "index.html" in zf.namelist()
            html = zf.read("index.html").decode("utf-8")
            low = html.lower()
            for bad in ("http://", "https://", "unpkg.com", "jsdelivr", "cdnjs"):
                assert bad not in low, f"External reference '{bad}' found in WebGL embed!"
            assert "OES_element_index_uint" in html
            assert "locWire.uPsxSnap" in html

        # Verify Unity RetroColliderImporter.cs recognizes new psx_* sheets and stays synced
        cs_a = open(os.path.join(REPO_ROOT, "assets_pack", "engine_scripts", "unity", "RetroColliderImporter.cs"), encoding="utf-8").read()
        cs_b = open(os.path.join(REPO_ROOT, "packages", "halftexel_studio", "assets", "engine_scripts", "unity", "RetroColliderImporter.cs"), encoding="utf-8").read()
        assert cs_a == cs_b, "Unity RetroColliderImporter.cs copies drifted out of sync!"
        assert '"psx_"' in cs_a, "RetroColliderImporter.cs missing 'psx_' filter token for new CC0 trim sheets!"

        # Verify all 6 CC0 256x256 trim sheets exist, including 1-bit alpha mask sheet #5
        tex_dir = os.path.join(REPO_ROOT, "assets_pack", "textures")
        expected_sheets = [
            "trim_corridor_concrete_256.png",
            "trim_industrial_metal_256.png",
            "trim_wood_doors_256.png",
            "trim_asphalt_curb_256.png",
            "psx_rusted_grates_alpha_256.png",
            "psx_tech_panels_pipes_256.png",
        ]
        for fn in expected_sheets:
            p = os.path.join(tex_dir, fn)
            assert os.path.isfile(p), f"Missing CC0 trim sheet: {p}"
            im = Image.open(p).convert("RGBA")
            assert im.size == (256, 256)
            if fn == "psx_rusted_grates_alpha_256.png":
                alpha = np.array(im)[:, :, 3]
                assert set(np.unique(alpha).tolist()) == {0, 255}, "Grate sheet must have strict 1-bit alpha {0, 255}"
                trans_ratio = float((alpha == 0).mean())
                assert 0.2 < trans_ratio < 0.85

        # Verify Studio bundle contains all 6 CC0 sheets
        with zipfile.ZipFile(os.path.join(dist, "HalfTexel_Studio_Bundle_v1.0.0.zip"), "r") as zf:
            bnames = zf.namelist()
            for fn in expected_sheets:
                assert any(n.endswith(fn) for n in bnames), f"Studio bundle missing {fn}"

        # Verify marketing GIFs exist and stay strictly under itch.io's 3 MB limit
        renders_dir = os.path.join(REPO_ROOT, "marketing", "renders")
        for gname in ("hero_showcase.gif", "turntable_corridor.gif"):
            gp = os.path.join(renders_dir, gname)
            assert os.path.isfile(gp), f"Missing marketing GIF: {gp}"
            assert os.path.getsize(gp) < 3 * 1024 * 1024, f"GIF exceeded 3 MB: {gp}"
