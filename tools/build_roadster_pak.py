"""通用版 Roadster UE 5.5.3 车模打包脚本（适配跨固件重打包或自定义 3D 模型）。

依赖：
  - 本机安装 Blender（命令行可调用 `blender`）
  - 本机 Python 3.10+
  - 从目标车机解包得到的原厂 PoppyseedEgo 目录（含 Content/Ego/Poppyseed/...）
  - 开源 Roadster 3D 模型（如 Jaagrav/Roadster 的 chassis.gltf）

用法示例：
  python3 tools/build_roadster_pak.py \\
    --gltf ./jaagrav_chassis.gltf \\
    --unpacked ./unpacked_poppyseed \\
    --out ./RoadsterEgo.pak \\
    --preview ./preview.png
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

BLENDER_SCRIPT_TEMPLATE = r"""
import bpy, bmesh, json, math, os, mathutils

GLTF_PATH = __GLTF_PATH__
OUT_DIR = __OUT_DIR__
PREVIEW_OUT = __PREVIEW_OUT__
os.makedirs(OUT_DIR, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=GLTF_PATH)

# 对齐 Poppyseed 原厂 4 个真车轮的轴距、轮距与离地间隙（单位：cm）
SCALE = 150.30
Y_MID = 0.0025
X_MID = 0.002
Z_ROCKER = -0.344
X_U_MID = 7.154
Z_CLEARANCE = 16.5

def to_ue(v):
    xu = (v.y - Y_MID) * SCALE + X_U_MID
    yu = (v.x - X_MID) * SCALE
    zu = (v.z - Z_ROCKER) * SCALE + Z_CLEARANCE
    return (xu, yu, zu)

def norm_to_ue(n):
    return (n.y, n.x, n.z)

MAT_MAP = {
    "car_paint":        ("fascia", 0),
    "black_matt":       ("fascia", 1),
    "Material.008":     ("fascia", 1),
    "Material.009":     ("fascia", 1),
    "Material.011":     ("fascia", 1),
    "Material.016":     ("fascia", 1),
    "Material.017":     ("fascia", 1),
    "black_body_paint": ("fascia", 1),
    "glass":            ("glass_translucent", 1),
    "glass2":           None,
    "ooooooo":          ("glass_translucent", 1),
    "Material.002":     ("light_front", 0),
    "Material.019":     ("light_front", 0),
    "Material.001":     ("light_rear", 1),
    "Material.024":     ("light_rear", 1),
    "Material.013":     ("interior", 14),
    "Material.010":     ("interior", 6),
    "Material.012":     ("interior", 6),
    "gray":             ("interior", 6),
    "light_gray":       ("interior", 4),
    "Material.018":     ("interior", 4),
}

DECIMATE_RATIO = {
    ("fascia", 0): 0.24,
    ("fascia", 1): 0.12,
    ("glass_translucent", 1): 0.55,
    ("interior", 14): 0.50,
}

src_meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
bucket_bms = {}
for o in src_meshes:
    mw = o.matrix_world
    deps = bpy.context.evaluated_depsgraph_get()
    eo = o.evaluated_get(deps)
    me = eo.to_mesh()
    me.transform(mw)
    bm_src = bmesh.new()
    bm_src.from_mesh(me)
    bmesh.ops.triangulate(bm_src, faces=bm_src.faces[:])
    uv_layer = bm_src.loops.layers.uv.active
    for f in bm_src.faces:
        m = me.materials[f.material_index] if f.material_index < len(me.materials) else None
        mname = m.name if m else "black_matt"
        key = MAT_MAP.get(mname, ("fascia", 1))
        if key is None:
            continue
        if key not in bucket_bms:
            bm_dst = bmesh.new()
            bm_dst.loops.layers.uv.new("UVMap")
            bucket_bms[key] = bm_dst
        bm_dst = bucket_bms[key]
        dst_uv = bm_dst.loops.layers.uv.active
        new_verts = [bm_dst.verts.new(l.vert.co) for l in f.loops]
        try:
            nf = bm_dst.faces.new(new_verts)
            if uv_layer:
                for l_src, l_dst in zip(f.loops, nf.loops):
                    l_dst[dst_uv].uv = l_src[uv_layer].uv
        except ValueError:
            pass
    bm_src.free()
    eo.to_mesh_clear()

bpy.ops.wm.read_factory_settings(use_empty=True)
groups_export = {}

for (grp, mat_idx), bm in sorted(bucket_bms.items()):
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=0.0001)
    me = bpy.data.meshes.new(f"{grp}_{mat_idx}")
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(f"{grp}_{mat_idx}", me)
    bpy.context.scene.collection.objects.link(obj)
    for p in me.polygons:
        p.use_smooth = True

    ratio = DECIMATE_RATIO.get((grp, mat_idx), 1.0)
    if ratio < 0.999 and len(me.polygons) > 500:
        mod = obj.modifiers.new("Dec", "DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.ratio = ratio
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=mod.name)
        me = obj.data
        for p in me.polygons:
            p.use_smooth = True

    es = obj.modifiers.new("EdgeSplit", "EDGE_SPLIT")
    es.split_angle = math.radians(38.0)
    es.use_edge_angle = True
    es.use_edge_sharp = True
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=es.name)
    me = obj.data
    for p in me.polygons:
        p.use_smooth = True

    bm2 = bmesh.new()
    bm2.from_mesh(me)
    bmesh.ops.triangulate(bm2, faces=bm2.faces[:])
    bm2.to_mesh(me)
    bm2.free()
    me.update()

    gdata = groups_export.setdefault(grp, {"verts": [], "norms": [], "uvs": [], "sections": []})
    base_v = len(gdata["verts"])
    vert_uv = [(0.0, 0.0)] * len(me.vertices)
    if me.uv_layers.active:
        uv_data = me.uv_layers.active.data
        for poly in me.polygons:
            for li in poly.loop_indices:
                vi = me.loops[li].vertex_index
                u, v = uv_data[li].uv
                vert_uv[vi] = (float(u), float(1.0 - v))

    for i, v in enumerate(me.vertices):
        xu, yu, zu = to_ue(v.co)
        nx, ny, nz = norm_to_ue(v.normal)
        gdata["verts"].append((xu, yu, zu))
        gdata["norms"].append((nx, ny, nz))
        gdata["uvs"].append(vert_uv[i])

    tris = []
    for poly in me.polygons:
        if len(poly.vertices) != 3:
            continue
        tris.extend([base_v + poly.vertices[0], base_v + poly.vertices[1], base_v + poly.vertices[2]])
    gdata["sections"].append((mat_idx, tris))

    if PREVIEW_OUT:
        for v in me.vertices:
            xu, yu, zu = to_ue(v.co)
            v.co = (xu / 100.0, -yu / 100.0, zu / 100.0)
        me.update()
        mat = bpy.data.materials.new(f"M_{grp}_{mat_idx}")
        col_map = {
            ("fascia", 0): (0.62, 0.65, 0.69, 1.0),
            ("fascia", 1): (0.05, 0.05, 0.05, 1.0),
            ("glass_translucent", 1): (0.14, 0.22, 0.30, 0.45),
            ("light_front", 0): (1.0, 1.0, 1.0, 1.0),
            ("light_rear", 1): (1.0, 0.05, 0.05, 1.0),
            ("interior", 14): (0.92, 0.92, 0.92, 1.0),
        }
        mat.diffuse_color = col_map.get((grp, mat_idx), (0.2, 0.2, 0.2, 1.0))
        me.materials.append(mat)

if PREVIEW_OUT:
    wheel_mat = bpy.data.materials.new("WheelMock")
    wheel_mat.diffuse_color = (0.12, 0.12, 0.14, 1.0)
    for wx, wy, wz in [
        (1.50313, 0.80474, 0.365), (1.50313, -0.80474, 0.365),
        (-1.36005, 0.80474, 0.365), (-1.36005, -0.80474, 0.365),
    ]:
        bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=0.365, depth=0.25, location=(wx, wy, wz), rotation=(math.pi/2, 0, 0))
        bpy.context.active_object.data.materials.append(wheel_mat)

    cam_data = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    cam.location = (-4.8, -4.2, 1.55)
    cam.rotation_euler = (mathutils.Vector((-0.4, 0.0, 0.45)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.render.engine = "BLENDER_WORKBENCH"
    bpy.context.scene.display.shading.light = "STUDIO"
    bpy.context.scene.display.shading.color_type = "MATERIAL"
    bpy.context.scene.render.resolution_x = 1000
    bpy.context.scene.render.resolution_y = 600
    bpy.context.scene.render.filepath = PREVIEW_OUT
    bpy.ops.render.render(write_still=True)

for grp, gdata in groups_export.items():
    out_path = os.path.join(OUT_DIR, f"{grp}.json")
    with open(out_path, "w") as f:
        json.dump(gdata, f)
    print(f"Saved {grp}: total_verts={len(gdata['verts'])}, sections={[(m, len(t)//3) for m, t in gdata['sections']]}")
"""


def main():
    ap = argparse.ArgumentParser(description="Build RoadsterEgo.pak for Tesla UnrealApViz (UE 5.5.3)")
    ap.add_argument("--gltf", required=True, help="Roadster .gltf/.glb 3D 模型路径（如 Jaagrav/Roadster chassis.gltf）")
    ap.add_argument("--unpacked", required=True, help="从车机解包出的原厂 PoppyseedEgo 目录路径")
    ap.add_argument("--out", required=True, help="输出的 RoadsterEgo.pak 路径")
    ap.add_argument("--preview", default="", help="可选：输出 Blender 预览图路径（.png）")
    ap.add_argument("--blender", default="blender", help="Blender 可执行文件路径（默认 blender）")
    args = ap.parse_args()

    gltf_path = os.path.abspath(args.gltf)
    unpacked_dir = os.path.abspath(args.unpacked)
    out_pak = os.path.abspath(args.out)
    preview_out = os.path.abspath(args.preview) if args.preview else ""

    tools_dir = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, tools_dir)
    import ue5_mesh_builder as mb

    with tempfile.TemporaryDirectory(prefix="roadster_export_") as export_dir:
        blender_script = (
            BLENDER_SCRIPT_TEMPLATE
            .replace("__GLTF_PATH__", repr(gltf_path))
            .replace("__OUT_DIR__", repr(export_dir))
            .replace("__PREVIEW_OUT__", repr(preview_out))
        )
        print("=== Step 1: Blender 导出与对齐网格 ===")
        subprocess.run([args.blender, "--background", "--python-expr", blender_script], check=True)

        print("=== Step 2: 重建 UE 5.5.3 StaticMesh 并打包 Pak v11 ===")
        pak_files: dict[str, bytes] = {}
        for root_dir, _, files in os.walk(unpacked_dir):
            for fn in files:
                full = os.path.join(root_dir, fn)
                rel = os.path.relpath(full, unpacked_dir).replace(os.sep, "/")
                with open(full, "rb") as f:
                    pak_files[rel] = f.read()

        groups = {}
        for name in ("fascia", "glass_translucent", "light_front", "light_rear", "interior"):
            p = os.path.join(export_dir, f"{name}.json")
            if os.path.exists(p):
                with open(p) as f:
                    groups[name] = json.load(f)

        replace_map = {
            "Content/Ego/Poppyseed/Components/Fascia/SM_Poppyseed_Fascia_Base": "fascia",
            "Content/Ego/Poppyseed/Components/Fascia/SM_Poppyseed_Fascia_Perf": "fascia",
            "Content/Ego/Poppyseed/Components/InstrumentPanel/SM_Poppyseed_Screen_Front": "glass_translucent",
            "Content/Ego/Poppyseed/Components/Light/SM_Poppyseed_Light_Static": "light_front",
            "Content/Ego/Poppyseed/Components/Light/SM_Poppyseed_Light_Rear": "light_rear",
            "Content/Ego/Poppyseed/Components/InteriorBody/SM_Poppyseed_Interior_Body_LHD": "interior",
            "Content/Ego/Poppyseed/Components/InteriorBody/SM_Poppyseed_Interior_Body_RHD": "interior",
        }

        replaced_bases = set(replace_map.keys())
        for base_rel, grp_name in replace_map.items():
            if (base_rel + ".uasset") not in pak_files:
                raise FileNotFoundError(f"解包目录缺少原厂资产: {base_rel}.uasset")
            g = groups[grp_name]
            nu, ne = mb.rebuild_static_mesh(
                pak_files[base_rel + ".uasset"],
                pak_files[base_rel + ".uexp"],
                g["verts"],
                g["norms"],
                g["uvs"],
                g["sections"],
            )
            pak_files[base_rel + ".uasset"] = nu
            pak_files[base_rel + ".uexp"] = ne
            print(f"Rebuilt {os.path.basename(base_rel)}: verts={len(g['verts'])}, uexp={len(ne):,} bytes")

        zeroed_files = 0
        for rel in sorted(list(pak_files.keys())):
            if not (rel.endswith(".uexp") or rel.endswith(".ubulk")):
                continue
            bn = os.path.basename(rel)
            if not (bn.startswith("SM_") or bn.startswith("SK_")):
                continue
            base_rel = rel.rsplit(".", 1)[0]
            if base_rel in replaced_bases:
                continue
            new_data, cnt = mb.zero_pos_vb_in_bytes(pak_files[rel])
            if cnt > 0:
                pak_files[rel] = new_data
                zeroed_files += 1

        print(f"Total zeroed old mesh files: {zeroed_files}")

        pak_bytes = mb.build_pak_v11("../../../UnrealApViz/", sorted(pak_files.items()))
        os.makedirs(os.path.dirname(out_pak) or ".", exist_ok=True)
        with open(out_pak, "wb") as f:
            f.write(pak_bytes)
        print(f"Built {out_pak}: {len(pak_bytes):,} bytes ({len(pak_bytes)/1024/1024:.2f} MB)")


if __name__ == "__main__":
    main()
