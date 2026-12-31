# SPDX-License-Identifier: GPL-3.0-or-later
"""Static AST linter for Blender 4.2-5.3+ safety and extensions.blender.org ToS compliance."""

import ast
import os
import re
import sys
import tomllib

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

OFFICIAL_BLENDER_TAGS = {
    "3D View", "Add Curve", "Add Mesh", "Animation", "Bake", "Camera",
    "Compositing", "Development", "Game Engine", "Geometry Nodes", "Grease Pencil",
    "Import-Export", "Lighting", "Material", "Mesh", "Modeling", "Node", "Object",
    "Paint", "Pipeline", "Physics", "Render", "Rigging", "Scene", "Sculpt",
    "Sequencer", "System", "Text Editor", "Tracking", "User Interface", "UV",
}

FORBIDDEN_IMPORTS = {
    "bgl", "PIL", "Pillow", "cv2", "scipy", "skimage", "requests", "torch", "matplotlib",
}

FORBIDDEN_ATTRS = {
    "bindcode",
    "select_edge",
    "vertex_selection",
    "edge_selection",
}

TOS_FORBIDDEN_WORDS = (
    "upgrade",
    "purchase",
    "donate",
    "donation",
    "patreon",
    "ko-fi",
    "kofi",
    "gumroad",
    "itch.io",
    "payhip",
    "pro version",
    "studio edition",
    "unlock pro",
    "license key",
    "buy now",
    "get pro",
    "halftexel_studio",
)

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")


def check_manifest(pkg_dir, is_core=False):
    errors = []
    manifest_path = os.path.join(pkg_dir, "blender_manifest.toml")
    if not os.path.isfile(manifest_path):
        return [f"{pkg_dir}: missing blender_manifest.toml"]

    with open(manifest_path, "rb") as f:
        data = tomllib.load(f)

    if data.get("schema_version") != "1.0.0":
        errors.append(f"{manifest_path}: schema_version must be '1.0.0'")
    if data.get("blender_version_min") != "4.2.0":
        errors.append(f"{manifest_path}: blender_version_min must be '4.2.0'")

    ext_id = data.get("id", "")
    if not ext_id.isidentifier() or "__" in ext_id or ext_id.startswith("_") or ext_id.endswith("_"):
        errors.append(f"{manifest_path}: invalid extension id '{ext_id}'")

    name = data.get("name", "")
    if "blender" in name.lower():
        errors.append(f"{manifest_path}: name '{name}' must not contain 'Blender'")

    version = data.get("version", "")
    if not SEMVER_RE.match(version):
        errors.append(f"{manifest_path}: version '{version}' is not valid SemVer")

    tagline = data.get("tagline", "")
    if not tagline or len(tagline) > 64 or tagline.endswith("."):
        errors.append(f"{manifest_path}: tagline invalid (len={len(tagline)}, trailing_dot={tagline.endswith('.')})")

    licenses = data.get("license", [])
    if "SPDX:GPL-3.0-or-later" not in licenses:
        errors.append(f"{manifest_path}: license must include 'SPDX:GPL-3.0-or-later'")

    tags = data.get("tags", [])
    invalid_tags = [t for t in tags if t not in OFFICIAL_BLENDER_TAGS]
    if invalid_tags:
        errors.append(f"{manifest_path}: invalid tags {invalid_tags}")

    perms = data.get("permissions", {})
    for perm_k, perm_v in perms.items():
        if not isinstance(perm_v, str) or len(perm_v) > 64 or perm_v.endswith("."):
            errors.append(f"{manifest_path}: permission '{perm_k}' reason invalid (len={len(str(perm_v))})")

    excludes = data.get("build", {}).get("paths_exclude_pattern", [])
    for required_ex in ("__pycache__/", "tests/", "docs/", "marketing/", "*.pyc"):
        if required_ex not in excludes:
            errors.append(f"{manifest_path}: build.paths_exclude_pattern missing '{required_ex}'")

    if is_core:
        website = data.get("website", "").lower()
        for bad_host in ("itch.io", "gumroad", "ko-fi", "payhip", "patreon", "stripe", "paypal"):
            if bad_host in website:
                errors.append(f"{manifest_path}: Core website must not point to commercial host '{bad_host}'")

    return errors


def check_python_file(filepath, pkg_name, is_core=False):
    errors = []
    with open(filepath, "r", encoding="utf-8") as f:
        src = f.read()

    try:
        tree = ast.parse(src, filename=filepath)
    except SyntaxError as exc:
        return [f"{filepath}: SyntaxError: {exc}"]

    for node in ast.walk(tree):
        # Forbidden third-party / removed imports & non-relative self-imports
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in FORBIDDEN_IMPORTS:
                    errors.append(f"{filepath}:{node.lineno}: forbidden import '{alias.name}'")
                if root == pkg_name:
                    errors.append(f"{filepath}:{node.lineno}: use relative import instead of '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                root = node.module.split(".")[0]
                if root in FORBIDDEN_IMPORTS:
                    errors.append(f"{filepath}:{node.lineno}: forbidden import from '{node.module}'")
                if root == pkg_name:
                    errors.append(f"{filepath}:{node.lineno}: use relative import instead of 'from {node.module}'")

        # Forbidden bl_info dict
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "bl_info":
                    errors.append(f"{filepath}:{node.lineno}: bl_info is forbidden in Blender 4.2+ Extensions")

        # Forbidden attributes (Blender 5.0+ removals)
        if isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_ATTRS:
                errors.append(f"{filepath}:{node.lineno}: forbidden Blender 5.0+ removed attr '.{node.attr}'")
            if node.attr == "node_tree" and isinstance(node.value, ast.Name) and "scene" in node.value.id.lower():
                errors.append(f"{filepath}:{node.lineno}: scene.node_tree removed in Blender 5.0+")
            if node.attr == "select" and isinstance(node.value, ast.Subscript):
                # Catches loop[uv_layer].select
                errors.append(f"{filepath}:{node.lineno}: subscript .select (likely BMLoopUV.select) removed in Blender 5.0+")

        # Forbidden template_palette(color=...) and export_vertex_color='NAME'
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "template_palette":
                for kw in node.keywords:
                    if kw.arg == "color":
                        errors.append(f"{filepath}:{node.lineno}: template_palette(color=...) removed in Blender 5.2")
            for kw in node.keywords:
                if kw.arg == "export_vertex_color" and isinstance(kw.value, ast.Constant) and kw.value.value == "NAME":
                    errors.append(f"{filepath}:{node.lineno}: export_vertex_color='NAME' fails on Blender 4.2")

        # Check dict-style subscripting on Blender scene/obj variables
        if isinstance(node, ast.Subscript):
            if isinstance(node.value, ast.Name) and node.value.id in ("obj", "scene", "src_obj", "col_obj"):
                if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                    errors.append(f"{filepath}:{node.lineno}: dict-style ID/bpy.props access {node.value.id}['{node.slice.value}']")

        # Check export_vertex_color='NAME' inside dict literals too
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if (
                    isinstance(k, ast.Constant) and k.value == "export_vertex_color"
                    and isinstance(v, ast.Constant) and v.value == "NAME"
                ):
                    errors.append(f"{filepath}:{node.lineno}: dict export_vertex_color='NAME' fails on Blender 4.2")

    # Ensure Panel.draw() never calls filesystem-mutating helpers like get_presets_dir/makedirs
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            is_panel = any(
                (isinstance(b, ast.Attribute) and b.attr == "Panel")
                or (isinstance(b, ast.Name) and b.id == "Panel")
                for b in node.bases
            )
            if not is_panel:
                continue
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == "draw":
                    for sub in ast.walk(item):
                        if isinstance(sub, ast.Call):
                            fn = sub.func
                            fname = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
                            if fname in ("get_presets_dir", "makedirs", "mkdir", "listdir"):
                                errors.append(f"{filepath}:{sub.lineno}: Panel.draw() must not call disk/dir helper '{fname}()'")

    # Check mat.use_nodes = True has a version < (5, 0, 0) guard nearby
    lines = src.splitlines()
    for i, line in enumerate(lines, start=1):
        if ".use_nodes = True" in line:
            window = "\n".join(lines[max(0, i - 3):i])
            if "bpy.app.version < (5, 0, 0)" not in window:
                errors.append(f"{filepath}:{i}: unguarded .use_nodes = True (add bpy.app.version < (5, 0, 0))")

    # Core extensions.blender.org ToS Section 6 scan
    if is_core:
        low_src = src.lower()
        for word in TOS_FORBIDDEN_WORDS:
            if word in low_src:
                errors.append(f"{filepath}: ToS Section 6 violation — forbidden Core string '{word}'")
        if re.search(r"\blite\b", low_src):
            errors.append(f"{filepath}: ToS Section 6 violation — forbidden Core term 'lite'")

    return errors


def audit_package(pkg_dir, is_core=False):
    pkg_name = os.path.basename(os.path.normpath(pkg_dir))
    errors = []
    errors.extend(check_manifest(pkg_dir, is_core=is_core))

    for root, dirs, files in os.walk(pkg_dir):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if fn.endswith(".py"):
                errors.extend(check_python_file(os.path.join(root, fn), pkg_name, is_core=is_core))
    return errors


def audit_core_listing_tos():
    """Verify the pasteable extensions.blender.org listing description is ToS Section 6 clean."""
    listing_path = os.path.join(REPO_ROOT, "marketing", "blender_extensions_listing.md")
    if not os.path.isfile(listing_path):
        return []
    with open(listing_path, "r", encoding="utf-8") as f:
        text = f.read()
    marker = "## Description (Ready to Paste on extensions.blender.org)"
    idx = text.find(marker)
    if idx < 0:
        return [f"{listing_path}: missing pasteable description section"]
    body = text[idx:].lower()
    # Strip trailing screenshots section which references local filenames/MANUAL_STEPS_SKIPPED.md
    shot_idx = body.find("## screenshots to upload")
    if shot_idx >= 0:
        body = body[:shot_idx]
    errors = []
    for word in TOS_FORBIDDEN_WORDS:
        if word in body:
            errors.append(f"{listing_path}: Core listing description contains forbidden ToS word '{word}'")
    if re.search(r"\blite\b", body):
        errors.append(f"{listing_path}: Core listing description contains forbidden ToS term 'lite'")
    return errors


def run_full_audit():
    core_dir = os.path.join(REPO_ROOT, "packages", "halftexel")
    studio_dir = os.path.join(REPO_ROOT, "packages", "halftexel_studio")

    all_errors = []
    all_errors.extend(audit_package(core_dir, is_core=True))
    all_errors.extend(audit_package(studio_dir, is_core=False))
    all_errors.extend(audit_core_listing_tos())
    return all_errors


def main():
    errors = run_full_audit()
    if errors:
        print(f"AST AUDIT FAILED ({len(errors)} error(s)):")
        for e in errors:
            print("  -", e)
        sys.exit(1)
    print("AST AUDIT PASSED: 0 Blender 5.0-5.3 API violations, 0 Core ToS Section 6 violations.")


if __name__ == "__main__":
    main()
