"""确定性参数化工业件模板生成器（零大模型调用，直接输出 build123d 代码）。"""

from __future__ import annotations


def generate_parametric_template_code() -> str:
    """生成通用、基于选中几何上下文的确定性 build123d 建模代码。

    特点：
    - 严格读取 `SELECTED_ELEMENTS`、`MODEL_BBOX`、`PARAMS` 中的真实 CAD 毫米 Z-up 坐标；
    - 适用于任意安装面法向量，保证配套件向原模型外侧生长并自动避让中心轴/凸台；
    - 支持 `l_bracket`（L 型支架 + 腰型孔 + 两侧防干涉三角形加强筋）、`adapter_plate`（过渡板）与 `flange_collar`（法兰套板）。
    """
    return '''import math
import numpy as np
import build123d as b3d

planes = [e for e in SELECTED_ELEMENTS if e.get("kind") == "plane"]
holes = [e for e in SELECTED_ELEMENTS if e.get("kind") == "hole"]
bbox = MODEL_BBOX
p = PARAMS

thickness = float(p.get("thickness_mm", 8.0))
flange_ext = float(p.get("flange_extension_mm", 60.0))
clearance = float(p.get("clearance_mm", 0.2))
hole_clear = float(p.get("mount_hole_clearance_mm", 0.5))
slot_count = int(p.get("base_slot_count", 2))
slot_dia = float(p.get("base_slot_diameter_mm", 6.6))
slot_len = float(p.get("base_slot_length_mm", 14.0))
rib_t = float(p.get("rib_thickness_mm", 5.0))
fillet_r = float(p.get("fillet_radius_mm", 2.0))
part_type = str(p.get("part_type", "l_bracket"))
extend_dir_key = str(p.get("extend_direction", "-X"))

dir_map = {
    "+X": np.array([1.0, 0.0, 0.0]),
    "-X": np.array([-1.0, 0.0, 0.0]),
    "+Y": np.array([0.0, 1.0, 0.0]),
    "-Y": np.array([0.0, -1.0, 0.0]),
    "+Z": np.array([0.0, 0.0, 1.0]),
    "-Z": np.array([0.0, 0.0, -1.0]),
}

model_center = np.array(bbox["center"], dtype=float)
if planes:
    base_plane = max(planes, key=lambda item: float(item.get("area", 0.0)))
    plane_pt = np.array(base_plane["center"], dtype=float)
    n_vec = np.array(base_plane["normal"], dtype=float)
else:
    plane_pt = np.array([bbox["center"][0], bbox["center"][1], bbox["max_z"]], dtype=float)
    n_vec = np.array([0.0, 0.0, 1.0], dtype=float)

n_vec = n_vec / (np.linalg.norm(n_vec) + 1e-12)
if np.dot(plane_pt - model_center, n_vec) < -1e-4:
    n_vec = -n_vec

cand_e = dir_map.get(extend_dir_key, np.array([-1.0, 0.0, 0.0]))
u_vec = cand_e - np.dot(cand_e, n_vec) * n_vec
if np.linalg.norm(u_vec) < 0.2:
    fallback = np.array([-1.0, 0.0, 0.0]) if abs(n_vec[0]) < 0.8 else np.array([0.0, -1.0, 0.0])
    u_vec = fallback - np.dot(fallback, n_vec) * n_vec
u_vec = u_vec / (np.linalg.norm(u_vec) + 1e-12)
v_vec = np.cross(n_vec, u_vec)
v_vec = v_vec / (np.linalg.norm(v_vec) + 1e-12)

corners = np.array([
    [x, y, z]
    for x in (bbox["min_x"], bbox["max_x"])
    for y in (bbox["min_y"], bbox["max_y"])
    for z in (bbox["min_z"], bbox["max_z"])
], dtype=float)
rel_corners = corners - plane_pt
box_u = rel_corners @ u_vec
box_v = rel_corners @ v_vec
box_n = rel_corners @ n_vec

u_min_body, u_max_body = float(box_u.min()), float(box_u.max())
v_min_body, v_max_body = float(box_v.min()), float(box_v.max())
n_max_body = float(box_n.max())

hole_specs = []
for h in holes:
    hc = np.array(h["center"], dtype=float)
    rel = hc - plane_pt
    hu = float(np.dot(rel, u_vec))
    hv = float(np.dot(rel, v_vec))
    hd = float(h.get("diameter") or 4.0) + hole_clear
    hole_specs.append((hu, hv, hd))

if hole_specs:
    u_lo = min(u_min_body, min(h[0] - h[2] * 1.8 for h in hole_specs))
    u_hi = max(u_max_body, max(h[0] + h[2] * 1.8 for h in hole_specs))
    v_lo = min(v_min_body, min(h[1] - h[2] * 1.8 for h in hole_specs))
    v_hi = max(v_max_body, max(h[1] + h[2] * 1.8 for h in hole_specs))
else:
    u_lo, u_hi = u_min_body, u_max_body
    v_lo, v_hi = v_min_body, v_max_body

pilot_dia = 0.0
if n_max_body > 0.2:
    if len(hole_specs) >= 3:
        hu_c = sum(h[0] for h in hole_specs) / len(hole_specs)
        hv_c = sum(h[1] for h in hole_specs) / len(hole_specs)
        min_hole_dist = min(math.hypot(h[0] - hu_c, h[1] - hv_c) - h[2] * 0.5 for h in hole_specs)
        pilot_dia = max(0.0, min(min_hole_dist * 1.6, min(u_hi - u_lo, v_hi - v_lo) * 0.65))
        pilot_center = (hu_c, hv_c)
    else:
        pilot_dia = min(u_hi - u_lo, v_hi - v_lo) * 0.55
        pilot_center = ((u_lo + u_hi) * 0.5, (v_lo + v_hi) * 0.5)
else:
    pilot_center = ((u_lo + u_hi) * 0.5, (v_lo + v_hi) * 0.5)

mount_origin = plane_pt + n_vec * clearance
mount_plane = b3d.Plane(
    origin=b3d.Vector(*mount_origin.tolist()),
    x_dir=b3d.Vector(*u_vec.tolist()),
    z_dir=b3d.Vector(*n_vec.tolist()),
)

plate_v_center = (v_lo + v_hi) * 0.5
plate_v_size = max(v_hi - v_lo, 20.0)

if part_type == "adapter_plate":
    plate_u_center = (u_lo + u_hi) * 0.5
    plate_u_size = max(u_hi - u_lo, 20.0) + max(flange_ext, 0.0) * 0.25
    with b3d.BuildPart() as bp:
        with b3d.BuildSketch(mount_plane):
            with b3d.Locations((plate_u_center, plate_v_center)):
                b3d.RectangleRounded(plate_u_size, plate_v_size, min(fillet_r, plate_v_size * 0.2))
            if pilot_dia > 2.0:
                with b3d.Locations(pilot_center):
                    b3d.Circle(pilot_dia * 0.5, mode=b3d.Mode.SUBTRACT)
            for hu, hv, hd in hole_specs:
                with b3d.Locations((hu, hv)):
                    b3d.Circle(hd * 0.5, mode=b3d.Mode.SUBTRACT)
        b3d.extrude(amount=thickness)
    result = bp.part

elif part_type == "flange_collar":
    outer_r = max(u_hi - u_lo, v_hi - v_lo) * 0.58
    center_uv = ((u_lo + u_hi) * 0.5, (v_lo + v_hi) * 0.5)
    with b3d.BuildPart() as bp:
        with b3d.BuildSketch(mount_plane):
            with b3d.Locations(center_uv):
                b3d.Circle(outer_r)
            if pilot_dia > 2.0:
                with b3d.Locations(pilot_center):
                    b3d.Circle(pilot_dia * 0.5, mode=b3d.Mode.SUBTRACT)
            for hu, hv, hd in hole_specs:
                with b3d.Locations((hu, hv)):
                    b3d.Circle(hd * 0.5, mode=b3d.Mode.SUBTRACT)
        b3d.extrude(amount=thickness)
    result = bp.part

else:
    u_flange_inner = u_max_body + clearance
    u_flange_outer = u_flange_inner + thickness
    plate_u_min = u_lo
    plate_u_max = u_flange_outer
    plate_u_size = plate_u_max - plate_u_min
    plate_u_center = (plate_u_min + plate_u_max) * 0.5
    base_len = max(flange_ext, 25.0)

    with b3d.BuildPart() as bp:
        with b3d.BuildSketch(mount_plane):
            with b3d.Locations((plate_u_center, plate_v_center)):
                b3d.Rectangle(plate_u_size, plate_v_size)
            if pilot_dia > 2.0:
                with b3d.Locations(pilot_center):
                    b3d.Circle(pilot_dia * 0.5, mode=b3d.Mode.SUBTRACT)
            for hu, hv, hd in hole_specs:
                with b3d.Locations((hu, hv)):
                    b3d.Circle(hd * 0.5, mode=b3d.Mode.SUBTRACT)
        b3d.extrude(amount=thickness)

        base_plane_origin = mount_origin + u_vec * u_flange_inner
        base_plane = b3d.Plane(
            origin=b3d.Vector(*base_plane_origin.tolist()),
            x_dir=b3d.Vector(*(-n_vec).tolist()),
            z_dir=b3d.Vector(*u_vec.tolist()),
        )
        base_x_min = -thickness
        base_x_max = base_len - thickness
        base_x_center = (base_x_min + base_x_max) * 0.5
        base_y_center = plate_v_center

        with b3d.BuildSketch(base_plane):
            with b3d.Locations((base_x_center, base_y_center)):
                b3d.Rectangle(base_len, plate_v_size)
            if slot_count > 0 and base_len > thickness + slot_dia * 2.0:
                slot_x = (thickness * 0.5 + base_x_max) * 0.55
                usable_span = max(plate_v_size - slot_dia * 2.2, 4.0)
                eff_slot_len = max(slot_len, slot_dia)
                eff_slot_len = min(eff_slot_len, max(slot_dia, (base_x_max - 4.0) * 0.7))
                for idx in range(slot_count):
                    if slot_count == 1:
                        sy = base_y_center
                    else:
                        frac = idx / (slot_count - 1) - 0.5
                        sy = base_y_center + frac * usable_span
                    with b3d.Locations((slot_x, sy)):
                        if eff_slot_len > slot_dia + 0.5:
                            b3d.SlotOverall(eff_slot_len, slot_dia, mode=b3d.Mode.SUBTRACT)
                        else:
                            b3d.Circle(slot_dia * 0.5, mode=b3d.Mode.SUBTRACT)
        b3d.extrude(amount=thickness)

        if rib_t > 0.5:
            rib_u_leg = min(plate_u_size * 0.62, max(12.0, (u_flange_inner - u_lo) * 0.55))
            rib_n_leg = min(base_len * 0.58, max(15.0, base_len - thickness - 6.0))
            for side in (-1.0, 1.0):
                if side > 0:
                    rib_v_start = v_max_body + clearance
                    rib_z_dir = v_vec
                    rib_x_dir = u_vec
                    pts = [
                        (u_flange_outer, -thickness),
                        (u_flange_outer, rib_n_leg),
                        (u_flange_inner - rib_u_leg, -thickness),
                    ]
                else:
                    rib_v_start = v_min_body - clearance
                    rib_z_dir = -v_vec
                    rib_x_dir = u_vec
                    pts = [
                        (u_flange_outer, thickness),
                        (u_flange_outer, -rib_n_leg),
                        (u_flange_inner - rib_u_leg, thickness),
                    ]
                rib_origin = mount_origin + v_vec * rib_v_start
                rib_plane = b3d.Plane(
                    origin=b3d.Vector(*rib_origin.tolist()),
                    x_dir=b3d.Vector(*rib_x_dir.tolist()),
                    z_dir=b3d.Vector(*rib_z_dir.tolist()),
                )
                with b3d.BuildSketch(rib_plane):
                    b3d.Polygon(*pts, align=None)
                b3d.extrude(amount=rib_t)

                bridge_u_origin = mount_origin + v_vec * (v_max_body if side > 0 else v_min_body)
                bridge_plane = b3d.Plane(
                    origin=b3d.Vector(*bridge_u_origin.tolist()),
                    x_dir=b3d.Vector(*u_vec.tolist()),
                    z_dir=b3d.Vector(*(v_vec if side > 0 else -v_vec).tolist()),
                )
                with b3d.BuildSketch(bridge_plane):
                    if side > 0:
                        with b3d.Locations(((plate_u_min + plate_u_max) * 0.5, -thickness * 0.5)):
                            b3d.Rectangle(plate_u_size, thickness)
                        with b3d.Locations(((u_flange_inner + u_flange_outer) * 0.5, (rib_n_leg - thickness) * 0.5)):
                            b3d.Rectangle(thickness, rib_n_leg + thickness)
                    else:
                        with b3d.Locations(((plate_u_min + plate_u_max) * 0.5, thickness * 0.5)):
                            b3d.Rectangle(plate_u_size, thickness)
                        with b3d.Locations(((u_flange_inner + u_flange_outer) * 0.5, (thickness - rib_n_leg) * 0.5)):
                            b3d.Rectangle(thickness, rib_n_leg + thickness)
                b3d.extrude(amount=clearance + rib_t)

    result = bp.part
'''
