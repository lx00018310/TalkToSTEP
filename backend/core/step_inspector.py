"""STEP/IGES 只读导入、平面/圆柱孔精确几何提取与逐面命名 GLB 导出。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import build123d as b3d
import numpy as np
import trimesh
from OCP.IFSelect import IFSelect_RetDone
from OCP.IGESControl import IGESControl_Reader

from backend.models import BoundingBoxModel, GeometricElement, StepInspectionResult


def _round3(value: float) -> float:
    rounded = round(float(value), 4)
    return 0.0 if abs(rounded) < 1e-9 else rounded


def _vec_tuple(vec: b3d.Vector | tuple[float, float, float]) -> tuple[float, float, float]:
    if isinstance(vec, b3d.Vector):
        return (_round3(vec.X), _round3(vec.Y), _round3(vec.Z))
    return (_round3(vec[0]), _round3(vec[1]), _round3(vec[2]))


def bbox_to_model(bbox: b3d.BoundBox) -> BoundingBoxModel:
    """将 build123d BoundBox 转换为序列化模型（单位 mm）。"""
    min_x, min_y, min_z = float(bbox.min.X), float(bbox.min.Y), float(bbox.min.Z)
    max_x, max_y, max_z = float(bbox.max.X), float(bbox.max.Y), float(bbox.max.Z)
    return BoundingBoxModel(
        min_x=_round3(min_x),
        min_y=_round3(min_y),
        min_z=_round3(min_z),
        max_x=_round3(max_x),
        max_y=_round3(max_y),
        max_z=_round3(max_z),
        size_x=_round3(max_x - min_x),
        size_y=_round3(max_y - min_y),
        size_z=_round3(max_z - min_z),
        center=(
            _round3((min_x + max_x) * 0.5),
            _round3((min_y + max_y) * 0.5),
            _round3((min_z + max_z) * 0.5),
        ),
    )


def load_cad_shape(file_path: Path) -> b3d.Shape:
    """以只读方式加载 STEP 或 IGES 模型，保持 CAD 原生毫米 Z-up 坐标。"""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"模型文件不存在: {path}")

    suffix = path.suffix.lower()
    if suffix in {".step", ".stp"}:
        shape = b3d.import_step(str(path))
    elif suffix in {".iges", ".igs"}:
        reader = IGESControl_Reader()
        status = reader.ReadFile(str(path))
        if status != IFSelect_RetDone:
            raise ValueError(f"IGES 文件读取失败: {path.name}")
        reader.TransferRoots()
        occ_shape = reader.OneShape()
        shape = b3d.Compound(occ_shape)
    else:
        raise ValueError(f"不支持的模型格式: {suffix}（仅支持 .step/.stp/.iges/.igs）")

    if shape is None or len(shape.faces()) == 0:
        raise ValueError(f"导入的模型不包含有效几何面: {path.name}")
    return shape


def _tessellate_face(face: b3d.Face, tolerance: float = 0.08) -> tuple[np.ndarray, np.ndarray]:
    """对单个 OCCT Face 进行三角化，返回原始毫米坐标下的 (vertices, triangles)。"""
    raw_verts, raw_tris = face.tessellate(tolerance)
    if not raw_verts or not raw_tris:
        return np.zeros((0, 3), dtype=np.float64), np.zeros((0, 3), dtype=np.int64)
    verts = np.array([[float(v.X), float(v.Y), float(v.Z)] for v in raw_verts], dtype=np.float64)
    tris = np.array(raw_tris, dtype=np.int64)
    return verts, tris


def _combine_meshes(parts: list[tuple[np.ndarray, np.ndarray]]) -> trimesh.Trimesh | None:
    """将多个 (vertices, triangles) 合并为单个 Trimesh，不改动任何顶点坐标。"""
    all_verts: list[np.ndarray] = []
    all_tris: list[np.ndarray] = []
    offset = 0
    for verts, tris in parts:
        if len(verts) == 0 or len(tris) == 0:
            continue
        all_verts.append(verts)
        all_tris.append(tris + offset)
        offset += len(verts)
    if not all_verts:
        return None
    mesh = trimesh.Trimesh(
        vertices=np.vstack(all_verts),
        faces=np.vstack(all_tris),
        process=False,
    )
    return mesh


def _plane_local_extents(verts: np.ndarray, normal: np.ndarray) -> tuple[float, float]:
    """计算平面顶点在其局部正交基底下的长宽跨度（mm）。"""
    if len(verts) < 2:
        return 0.0, 0.0
    n = normal / (np.linalg.norm(normal) + 1e-12)
    ref = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(n, ref)
    u /= np.linalg.norm(u) + 1e-12
    v = np.cross(n, u)
    proj_u = verts @ u
    proj_v = verts @ v
    span_u = float(proj_u.max() - proj_u.min())
    span_v = float(proj_v.max() - proj_v.min())
    return (_round3(max(span_u, span_v)), _round3(min(span_u, span_v)))


def _is_internal_cylinder(face: b3d.Face) -> tuple[bool, np.ndarray, np.ndarray, float]:
    """判定圆柱面是否为内孔，并返回 (is_internal, axis_origin, axis_dir, radius)。"""
    axis = face.axis_of_rotation
    axis_origin = np.array([float(axis.position.X), float(axis.position.Y), float(axis.position.Z)])
    axis_dir = np.array([float(axis.direction.X), float(axis.direction.Y), float(axis.direction.Z)])
    axis_dir = axis_dir / (np.linalg.norm(axis_dir) + 1e-12)
    radius = float(face.radius)

    # 在柱面中点采样表面点与外法向量：若法向量指向轴线，则为内孔
    sample_pt = face.position_at(0.5, 0.5)
    sample_n = face.normal_at(sample_pt)
    p = np.array([float(sample_pt.X), float(sample_pt.Y), float(sample_pt.Z)])
    n = np.array([float(sample_n.X), float(sample_n.Y), float(sample_n.Z)])
    rel = p - axis_origin
    radial = rel - np.dot(rel, axis_dir) * axis_dir
    is_internal = float(np.dot(n, radial)) < 0.0
    return is_internal, axis_origin, axis_dir, radius


def _canonical_direction(vec: np.ndarray) -> np.ndarray:
    """将无向轴线归一化到确定符号，便于同轴半圆柱面合并。"""
    v = vec / (np.linalg.norm(vec) + 1e-12)
    for comp in v:
        if abs(comp) > 1e-4:
            return v if comp > 0 else -v
    return v


@dataclass
class _HoleCluster:
    """合并同一圆柱孔被 OCCT 拆分为多个半圆柱面的临时聚簇。"""

    face_indices: list[int] = field(default_factory=list)
    axis_origin: np.ndarray = field(default_factory=lambda: np.zeros(3))
    axis_dir: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.0, 1.0]))
    radius: float = 0.0
    area: float = 0.0
    meshes: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)

    def matches(self, origin: np.ndarray, direction: np.ndarray, radius: float, verts: np.ndarray) -> bool:
        if abs(self.radius - radius) > 0.08:
            return False
        d = _canonical_direction(direction)
        if abs(float(np.dot(self.axis_dir, d))) < 0.998:
            return False
        # 计算两轴线之间的垂直距离
        diff = origin - self.axis_origin
        perp = diff - np.dot(diff, self.axis_dir) * self.axis_dir
        if float(np.linalg.norm(perp)) > 0.08:
            return False
        # 确认轴向投影区间存在接触或重叠（避免把相距较远的同轴孔合并）
        if not self.meshes or len(verts) == 0:
            return True
        existing_verts = np.vstack([m[0] for m in self.meshes if len(m[0]) > 0])
        t_exist = (existing_verts - self.axis_origin) @ self.axis_dir
        t_new = (verts - self.axis_origin) @ self.axis_dir
        return float(t_new.max()) >= float(t_exist.min()) - 0.1 and float(t_new.min()) <= float(t_exist.max()) + 0.1


def inspect_step_file(
    file_path: Path,
    export_glb_path: Path | None = None,
    tessellation_tolerance: float = 0.08,
) -> StepInspectionResult:
    """解析 STEP/IGES 文件中的平面与圆柱孔，并可选导出逐面命名 GLB。"""
    path = Path(file_path)
    shape = load_cad_shape(path)
    faces = list(shape.faces())
    solids = list(shape.solids())
    model_bbox = bbox_to_model(shape.bounding_box())

    planes: list[GeometricElement] = []
    hole_clusters: list[_HoleCluster] = []
    scene = trimesh.Scene() if export_glb_path is not None else None
    other_meshes: list[tuple[np.ndarray, np.ndarray]] = []

    plane_counter = 0
    for idx, face in enumerate(faces):
        verts, tris = _tessellate_face(face, tolerance=tessellation_tolerance)
        geom_name = str(face.geom_type).split(".")[-1].upper()

        if geom_name == "PLANE":
            plane_counter += 1
            eid = f"plane_{plane_counter:03d}"
            normal_vec = face.normal_at(face.center())
            normal_np = np.array([float(normal_vec.X), float(normal_vec.Y), float(normal_vec.Z)])
            n_norm = np.linalg.norm(normal_np)
            if n_norm > 1e-12:
                normal_np = normal_np / n_norm

            width, height = _plane_local_extents(verts, normal_np)
            center = face.center()
            area = float(face.area)
            fbbox = bbox_to_model(face.bounding_box())
            label = (
                f"平面 {width:.1f}×{height:.1f} mm · "
                f"法向({normal_np[0]:.2f}, {normal_np[1]:.2f}, {normal_np[2]:.2f})"
            )
            planes.append(
                GeometricElement(
                    id=eid,
                    kind="plane",
                    face_index=idx,
                    center=_vec_tuple(center),
                    normal=(_round3(normal_np[0]), _round3(normal_np[1]), _round3(normal_np[2])),
                    area=_round3(area),
                    bbox=fbbox,
                    width=width,
                    height=height,
                    label=label,
                )
            )
            if scene is not None:
                mesh = _combine_meshes([(verts, tris)])
                if mesh is not None:
                    scene.add_geometry(mesh, node_name=eid, geom_name=eid)
            continue

        if geom_name == "CYLINDER":
            try:
                is_internal, axis_origin, axis_dir, radius = _is_internal_cylinder(face)
            except Exception:
                is_internal = False
                axis_origin = np.zeros(3)
                axis_dir = np.array([0.0, 0.0, 1.0])
                radius = 0.0

            if is_internal and radius > 0.05:
                matched = None
                for cluster in hole_clusters:
                    if cluster.matches(axis_origin, axis_dir, radius, verts):
                        matched = cluster
                        break
                if matched is None:
                    matched = _HoleCluster(
                        axis_origin=axis_origin,
                        axis_dir=_canonical_direction(axis_dir),
                        radius=radius,
                    )
                    hole_clusters.append(matched)
                matched.face_indices.append(idx)
                matched.area += float(face.area)
                matched.meshes.append((verts, tris))
                continue

        # 非平面且非内圆柱孔的曲面统一归入背景展示网格，确保完整外观
        other_meshes.append((verts, tris))

    # 汇总合并后的圆柱孔特征并写入 GLB 独立节点
    holes: list[GeometricElement] = []
    for h_idx, cluster in enumerate(hole_clusters, start=1):
        eid = f"hole_{h_idx:03d}"
        valid_verts = [m[0] for m in cluster.meshes if len(m[0]) > 0]
        if valid_verts:
            stacked = np.vstack(valid_verts)
            proj = (stacked - cluster.axis_origin) @ cluster.axis_dir
            t_min, t_max = float(proj.min()), float(proj.max())
            depth = max(0.0, t_max - t_min)
            center_np = cluster.axis_origin + ((t_min + t_max) * 0.5) * cluster.axis_dir
            min_pt = stacked.min(axis=0)
            max_pt = stacked.max(axis=0)
            hbbox = BoundingBoxModel(
                min_x=_round3(min_pt[0]),
                min_y=_round3(min_pt[1]),
                min_z=_round3(min_pt[2]),
                max_x=_round3(max_pt[0]),
                max_y=_round3(max_pt[1]),
                max_z=_round3(max_pt[2]),
                size_x=_round3(max_pt[0] - min_pt[0]),
                size_y=_round3(max_pt[1] - min_pt[1]),
                size_z=_round3(max_pt[2] - min_pt[2]),
                center=(_round3(center_np[0]), _round3(center_np[1]), _round3(center_np[2])),
            )
        else:
            depth = 0.0
            center_np = cluster.axis_origin
            hbbox = model_bbox

        diameter = cluster.radius * 2.0
        # 校验圆柱包角：仅保留构成孔壁的圆柱面（排除极小局部圆角误判，包角至少 > 170°）
        circumference = 2.0 * math.pi * cluster.radius
        expected_full_area = circumference * max(depth, 1e-4)
        coverage_ratio = cluster.area / expected_full_area if expected_full_area > 0 else 0.0
        if coverage_ratio < 0.45:
            # 属于内圆角过渡面而非安装孔，归回其他背景面
            other_meshes.extend(cluster.meshes)
            continue

        actual_id = f"hole_{len(holes) + 1:03d}"
        label = f"圆柱孔 Ø{diameter:.2f} mm · 深 {depth:.1f} mm"
        holes.append(
            GeometricElement(
                id=actual_id,
                kind="hole",
                face_index=cluster.face_indices[0],
                center=(_round3(center_np[0]), _round3(center_np[1]), _round3(center_np[2])),
                normal=(
                    _round3(cluster.axis_dir[0]),
                    _round3(cluster.axis_dir[1]),
                    _round3(cluster.axis_dir[2]),
                ),
                area=_round3(cluster.area),
                bbox=hbbox,
                diameter=_round3(diameter),
                radius=_round3(cluster.radius),
                depth=_round3(depth),
                is_internal=True,
                label=label,
            )
        )
        if scene is not None:
            mesh = _combine_meshes(cluster.meshes)
            if mesh is not None:
                scene.add_geometry(mesh, node_name=actual_id, geom_name=actual_id)

    # 按面积降序排平面（常用大安装面排前面），孔按直径升序排（安装小孔在前）
    planes.sort(key=lambda item: item.area, reverse=True)
    holes.sort(key=lambda item: (item.diameter or 0.0, item.center[0], item.center[1]))

    glb_str: str | None = None
    if scene is not None and export_glb_path is not None:
        other_mesh = _combine_meshes(other_meshes)
        if other_mesh is not None:
            scene.add_geometry(other_mesh, node_name="other_faces", geom_name="other_faces")
        export_glb_path.parent.mkdir(parents=True, exist_ok=True)
        glb_bytes = scene.export(file_type="glb")
        export_glb_path.write_bytes(glb_bytes)
        glb_str = str(export_glb_path.resolve())

    element_map = {el.id: el for el in [*planes, *holes]}
    return StepInspectionResult(
        source_filename=path.name,
        solid_count=max(len(solids), 1),
        total_face_count=len(faces),
        bbox=model_bbox,
        planes=planes,
        holes=holes,
        element_map=element_map,
        glb_path=glb_str,
    )


def export_shape_to_glb(
    shape: b3d.Shape,
    glb_path: Path,
    node_name: str = "companion_part",
    tolerance: float = 0.08,
) -> Path:
    """将 build123d 实体导出为保持 CAD 原生毫米 Z-up 坐标的 GLB。"""
    parts = [_tessellate_face(face, tolerance=tolerance) for face in shape.faces()]
    mesh = _combine_meshes(parts)
    if mesh is None:
        raise ValueError("实体三角化结果为空，无法导出 GLB")
    scene = trimesh.Scene()
    scene.add_geometry(mesh, node_name=node_name, geom_name=node_name)
    glb_path.parent.mkdir(parents=True, exist_ok=True)
    glb_path.write_bytes(scene.export(file_type="glb"))
    return glb_path
