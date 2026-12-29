"""双输出离线可视化预览生成器：
1. 静态多视角标注工程预览图（SVG + PNG），供 AI Agent 与用户直接看图核验几何；
2. 单文件离线 3D 交互预览 HTML（零网络、零后端、浏览器双击即开），支持 Z-up 旋转缩放、
   Z 轴剖切、原模型半透明切换、点击选中平面/孔位并一键复制元素 ID 与坐标回传给 AI Agent。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import numpy as np
import trimesh

from talktostep.models import BoundingBoxModel, GeometricElement, PreviewArtifacts


def _load_glb_groups(glb_path: Path, default_role: str) -> list[dict[str, Any]]:
    """从逐面命名 GLB 中提取紧凑三角网格分组，保持 CAD 原生毫米 Z-up 坐标。"""
    loaded = trimesh.load(str(glb_path), force="scene")
    groups: list[dict[str, Any]] = []
    if isinstance(loaded, trimesh.Scene):
        items = list(loaded.geometry.items())
    elif isinstance(loaded, trimesh.Trimesh):
        items = [(default_role, loaded)]
    else:
        return groups

    for name, geom in items:
        if not isinstance(geom, trimesh.Trimesh) or len(geom.vertices) == 0 or len(geom.faces) == 0:
            continue
        verts = np.asarray(geom.vertices, dtype=np.float64)
        faces = np.asarray(geom.faces, dtype=np.int64)
        groups.append(
            {
                "id": str(name),
                "role": default_role,
                "vertices": verts,
                "faces": faces,
            }
        )
    return groups


def _project_points_ortho(
    verts: np.ndarray,
    view_dir: np.ndarray,
    up_hint: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """将 3D 顶点正交投影到 (u, v, depth) 视图坐标系（CAD Z-up）。"""
    fwd = view_dir / (np.linalg.norm(view_dir) + 1e-12)
    right = np.cross(fwd, up_hint)
    if np.linalg.norm(right) < 1e-6:
        right = np.cross(fwd, np.array([0.0, 1.0, 0.0]))
    right = right / (np.linalg.norm(right) + 1e-12)
    up = np.cross(right, fwd)
    up = up / (np.linalg.norm(up) + 1e-12)
    u = verts @ right
    v = verts @ up
    depth = verts @ fwd
    return u, v, depth


def _build_quad_view_svg_and_png(
    groups: list[dict[str, Any]],
    elements: list[GeometricElement],
    highlight_ids: set[str],
    title: str,
    subtitle: str,
    svg_path: Path,
    png_path: Path | None,
) -> tuple[Path, Path | None]:
    """生成 2×2 四视图（主视图 / 左视图 / 俯视图 / 等轴测图）静态标注 SVG 与 PNG。"""
    all_verts = [g["vertices"] for g in groups if len(g["vertices"]) > 0]
    if not all_verts:
        raise ValueError("无有效三维网格，无法生成预览图")
    stacked = np.vstack(all_verts)
    bb_min = stacked.min(axis=0)
    bb_max = stacked.max(axis=0)
    center = (bb_min + bb_max) * 0.5
    size = bb_max - bb_min

    # 四个标准 CAD Z-up 视角：(key, label, view_dir_towards_scene, up_vec)
    views = [
        ("front", "FRONT (主视图 -Y→+Y)", np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0])),
        ("left", "LEFT (左视图 -X→+X)", np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0])),
        ("top", "TOP (俯视图 +Z→-Z)", np.array([0.0, 0.0, -1.0]), np.array([0.0, 1.0, 0.0])),
        (
            "iso",
            "ISOMETRIC (等轴测)",
            np.array([-1.0, 1.0, -0.82]) / math.sqrt(1.0 + 1.0 + 0.82 * 0.82),
            np.array([0.0, 0.0, 1.0]),
        ),
    ]

    canvas_w, canvas_h = 1600, 1080
    header_h = 68
    pad = 24
    cell_w = (canvas_w - pad * 3) / 2.0
    cell_h = (canvas_h - header_h - pad * 3) / 2.0

    # 为每个视图预计算三角面深度排序与光照着色
    light_dir = np.array([-0.45, -0.55, 0.70])
    light_dir /= np.linalg.norm(light_dir)

    svg_parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {canvas_w} {canvas_h}" width="{canvas_w}" height="{canvas_h}">',
        '<rect x="0" y="0" width="100%" height="100%" fill="#f8fafc"/>',
        f'<rect x="0" y="0" width="{canvas_w}" height="{header_h}" fill="#0f172a"/>',
        f'<text x="24" y="30" font-family="Segoe UI,Microsoft YaHei,sans-serif" font-size="20" font-weight="700" fill="#f8fafc">{xml_escape(title)}</text>',
        f'<text x="24" y="54" font-family="Segoe UI,Microsoft YaHei,sans-serif" font-size="13" fill="#94a3b8">{xml_escape(subtitle)} · BBOX(mm): {size[0]:.2f} × {size[1]:.2f} × {size[2]:.2f} · CAD Z-up</text>',
        '<circle cx="1320" cy="34" r="6" fill="#94a3b8"/><text x="1332" y="39" font-family="Segoe UI,sans-serif" font-size="12" fill="#e2e8f0">原模型</text>',
        '<circle cx="1400" cy="34" r="6" fill="#3b82f6"/><text x="1412" y="39" font-family="Segoe UI,sans-serif" font-size="12" fill="#e2e8f0">生成件</text>',
        '<circle cx="1480" cy="34" r="6" fill="#f59e0b"/><text x="1492" y="39" font-family="Segoe UI,sans-serif" font-size="12" fill="#e2e8f0">高亮特征</text>',
    ]

    # 可选同步绘制 Pillow PNG
    pil_img = None
    pil_draw = None
    if png_path is not None:
        try:
            from PIL import Image, ImageDraw

            pil_img = Image.new("RGB", (canvas_w, canvas_h), (248, 250, 252))
            pil_draw = ImageDraw.Draw(pil_img)
            pil_draw.rectangle([(0, 0), (canvas_w, header_h)], fill=(15, 23, 42))
            pil_draw.text((24, 14), title, fill=(248, 250, 252))
            pil_draw.text(
                (24, 40),
                f"{subtitle} | BBOX(mm): {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} | CAD Z-up",
                fill=(148, 163, 184),
            )
        except ImportError:
            png_path = None

    # 选择需要标注的关键元素（最多标 8 个，优先高亮 + 前几个孔/大平面）
    annotated_elements: list[GeometricElement] = []
    for el in elements:
        if el.id in highlight_ids:
            annotated_elements.append(el)
    for el in elements:
        if el.id not in highlight_ids and len(annotated_elements) < 8:
            annotated_elements.append(el)

    for v_idx, (_vkey, vtitle, vdir, vup) in enumerate(views):
        col = v_idx % 2
        row = v_idx // 2
        x0 = pad + col * (cell_w + pad)
        y0 = header_h + pad + row * (cell_h + pad)

        svg_parts.append(
            f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{cell_w:.1f}" height="{cell_h:.1f}" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"/>'
        )
        svg_parts.append(
            f'<text x="{x0 + 14:.1f}" y="{y0 + 26:.1f}" font-family="Segoe UI,Microsoft YaHei,sans-serif" font-size="14" font-weight="600" fill="#1e293b">{xml_escape(vtitle)}</text>'
        )
        if pil_draw is not None:
            pil_draw.rectangle([(x0, y0), (x0 + cell_w, y0 + cell_h)], fill=(255, 255, 255), outline=(203, 213, 225), width=2)
            pil_draw.text((x0 + 14, y0 + 12), vtitle, fill=(30, 41, 59))

        # 投影全部顶点确定缩放系数
        rel_all = stacked - center
        u_all, v_all, _ = _project_points_ortho(rel_all, vdir, vup)
        span_u = max(float(u_all.max() - u_all.min()), 1.0)
        span_v = max(float(v_all.max() - v_all.min()), 1.0)
        inner_pad = 44.0
        scale = min((cell_w - inner_pad * 2) / span_u, (cell_h - inner_pad * 2 - 18) / span_v)
        cx_cell = x0 + cell_w * 0.5
        cy_cell = y0 + 18.0 + (cell_h - 18.0) * 0.5
        u_mid = (float(u_all.min()) + float(u_all.max())) * 0.5
        v_mid = (float(v_all.min()) + float(v_all.max())) * 0.5

        def to_px(u_val: float, v_val: float) -> tuple[float, float]:
            return (cx_cell + (u_val - u_mid) * scale, cy_cell - (v_val - v_mid) * scale)

        # 收集所有可见三角面（按深度从远到近排序：depth 越大越远）
        tri_draw_list: list[tuple[float, list[tuple[float, float]], tuple[int, int, int], tuple[int, int, int]]] = []
        for g in groups:
            verts = g["vertices"] - center
            faces = g["faces"]
            u, v, d = _project_points_ortho(verts, vdir, vup)

            # 计算每个三角面法向与平均深度
            p0 = verts[faces[:, 0]]
            p1 = verts[faces[:, 1]]
            p2 = verts[faces[:, 2]]
            normals = np.cross(p1 - p0, p2 - p0)
            norms = np.linalg.norm(normals, axis=1, keepdims=True) + 1e-12
            normals = normals / norms

            # 简单漫反射光照
            ndotl = np.abs(normals @ light_dir)
            shade = 0.42 + 0.55 * ndotl

            gid = g["id"]
            role = g["role"]
            if gid in highlight_ids:
                base_rgb = (245, 158, 11)
                edge_rgb = (180, 83, 9)
            elif role == "part":
                base_rgb = (59, 130, 246)
                edge_rgb = (29, 78, 216)
            else:
                base_rgb = (148, 163, 184)
                edge_rgb = (71, 85, 105)

            # 若面数极大则温和抽样上限以保持 SVG 轻量
            step = max(1, len(faces) // 2200)
            for idx in range(0, len(faces), step):
                i0, i1, i2 = int(faces[idx, 0]), int(faces[idx, 1]), int(faces[idx, 2])
                depth_avg = float(d[i0] + d[i1] + d[i2]) / 3.0
                sh = float(shade[idx])
                fill_rgb = (
                    min(255, int(base_rgb[0] * sh + 25)),
                    min(255, int(base_rgb[1] * sh + 25)),
                    min(255, int(base_rgb[2] * sh + 25)),
                )
                pts = [to_px(float(u[i0]), float(v[i0])), to_px(float(u[i1]), float(v[i1])), to_px(float(u[i2]), float(v[i2]))]
                tri_draw_list.append((depth_avg, pts, fill_rgb, edge_rgb))

        # 画家算法：从远到近（depth 大 -> 小）
        tri_draw_list.sort(key=lambda item: item[0], reverse=True)
        for _depth, pts, fill_rgb, edge_rgb in tri_draw_list:
            pts_str = " ".join(f"{px_v:.1f},{py_v:.1f}" for px_v, py_v in pts)
            fill_hex = f"#{fill_rgb[0]:02x}{fill_rgb[1]:02x}{fill_rgb[2]:02x}"
            edge_hex = f"#{edge_rgb[0]:02x}{edge_rgb[1]:02x}{edge_rgb[2]:02x}"
            svg_parts.append(
                f'<polygon points="{pts_str}" fill="{fill_hex}" stroke="{edge_hex}" stroke-width="0.35" stroke-linejoin="round"/>'
            )
            if pil_draw is not None:
                pil_draw.polygon(pts, fill=fill_rgb, outline=edge_rgb)

        # 在等轴测与正交视图上叠加关键元素 ID 标注点
        if annotated_elements and _vkey in ("iso", "top"):
            for el in annotated_elements:
                ec = np.array(el.center, dtype=float) - center
                eu, ev, _ = _project_points_ortho(ec.reshape(1, 3), vdir, vup)
                px_e, py_e = to_px(float(eu[0]), float(ev[0]))
                color = "#d97706" if el.id in highlight_ids else "#059669"
                svg_parts.append(f'<circle cx="{px_e:.1f}" cy="{py_e:.1f}" r="3.5" fill="{color}" stroke="#ffffff" stroke-width="1"/>')
                svg_parts.append(
                    f'<text x="{px_e + 6:.1f}" y="{py_e - 4:.1f}" font-family="Consolas,monospace" font-size="11" font-weight="700" fill="{color}">{xml_escape(el.id)}</text>'
                )
                if pil_draw is not None:
                    c_rgb = (217, 119, 6) if el.id in highlight_ids else (5, 150, 105)
                    pil_draw.ellipse([(px_e - 4, py_e - 4), (px_e + 4, py_e + 4)], fill=c_rgb, outline=(255, 255, 255))
                    pil_draw.text((px_e + 6, py_e - 10), el.id, fill=c_rgb)

    svg_parts.append("</svg>")
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.write_text("\n".join(svg_parts), encoding="utf-8")

    saved_png: Path | None = None
    if pil_img is not None and png_path is not None:
        png_path.parent.mkdir(parents=True, exist_ok=True)
        pil_img.save(str(png_path), format="PNG")
        saved_png = png_path

    return svg_path, saved_png


def _serialize_scene_for_html(
    groups: list[dict[str, Any]],
    elements: list[GeometricElement],
    highlight_ids: set[str],
    title: str,
    subtitle: str,
    interference_summary: str | None = None,
) -> dict[str, Any]:
    """将三维网格与元素元数据序列化为紧凑 JSON，供离线单文件 3D HTML 直接渲染与点选。"""
    all_verts = [g["vertices"] for g in groups if len(g["vertices"]) > 0]
    stacked = np.vstack(all_verts)
    bb_min = stacked.min(axis=0)
    bb_max = stacked.max(axis=0)
    center = (bb_min + bb_max) * 0.5
    size = bb_max - bb_min

    meshes_payload: list[dict[str, Any]] = []
    for g in groups:
        verts = g["vertices"]
        faces = g["faces"]
        # 压缩到 2 位小数足够 0.01mm 工业交互预览精度，同时大幅减小 HTML 体积
        v_flat = [round(float(val), 2) for val in verts.reshape(-1)]
        f_flat = [int(idx) for idx in faces.reshape(-1)]
        meshes_payload.append(
            {
                "id": g["id"],
                "role": g["role"],
                "highlighted": g["id"] in highlight_ids,
                "v": v_flat,
                "f": f_flat,
            }
        )

    return {
        "title": title,
        "subtitle": subtitle,
        "interference": interference_summary or "",
        "bbox": {
            "min": [round(float(x), 3) for x in bb_min],
            "max": [round(float(x), 3) for x in bb_max],
            "center": [round(float(x), 3) for x in center],
            "size": [round(float(x), 3) for x in size],
        },
        "elements": [el.model_dump() for el in elements],
        "meshes": meshes_payload,
    }


_OFFLINE_HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>__TITLE__ — TalkToSTEP 离线 3D 交互预览</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; font-family: "Segoe UI","Microsoft YaHei",sans-serif; background: #0f172a; color: #e2e8f0; display: flex; height: 100vh; overflow: hidden; }
  #viewport-wrap { flex: 1; position: relative; display: flex; flex-direction: column; }
  #topbar { height: 48px; background: #1e293b; border-bottom: 1px solid #334155; display: flex; align-items: center; padding: 0 16px; gap: 10px; flex-wrap: nowrap; overflow-x: auto; }
  #topbar .brand { font-weight: 700; color: #38bdf8; white-space: nowrap; }
  #topbar .sub { font-size: 12px; color: #94a3b8; white-space: nowrap; }
  .btn { background: #334155; color: #f8fafc; border: 1px solid #475569; border-radius: 6px; padding: 5px 10px; font-size: 12px; cursor: pointer; white-space: nowrap; }
  .btn:hover { background: #475569; }
  .btn.primary { background: #2563eb; border-color: #3b82f6; }
  .btn.primary:hover { background: #1d4ed8; }
  canvas { flex: 1; width: 100%; height: calc(100vh - 48px); display: block; cursor: grab; background: radial-gradient(circle at 50% 45%, #1e293b 0%, #0f172a 100%); }
  canvas:active { cursor: grabbing; }
  #hud { position: absolute; left: 14px; bottom: 14px; background: rgba(15,23,42,0.86); border: 1px solid #334155; border-radius: 8px; padding: 10px 12px; font-size: 12px; line-height: 1.5; pointer-events: none; }
  #sidebar { width: 340px; background: #111827; border-left: 1px solid #334155; display: flex; flex-direction: column; }
  .panel { padding: 12px 14px; border-bottom: 1px solid #1f2937; }
  .panel h3 { margin: 0 0 8px 0; font-size: 13px; color: #93c5fd; }
  .ctrl-row { display: flex; align-items: center; justify-content: space-between; font-size: 12px; margin: 6px 0; gap: 8px; }
  .ctrl-row input[type="range"] { flex: 1; }
  #search { width: 100%; padding: 6px 8px; border-radius: 6px; border: 1px solid #334155; background: #1e293b; color: #f8fafc; font-size: 12px; margin-bottom: 8px; }
  #el-list { flex: 1; overflow-y: auto; padding: 6px 10px; }
  .el-item { padding: 7px 9px; margin-bottom: 6px; border-radius: 6px; border: 1px solid #1f2937; background: #1e293b; cursor: pointer; font-size: 12px; }
  .el-item:hover { border-color: #38bdf8; }
  .el-item.selected { border-color: #f59e0b; background: #3b2f13; }
  .el-id { font-family: Consolas, monospace; font-weight: 700; color: #38bdf8; }
  .el-item.selected .el-id { color: #fbbf24; }
  .el-meta { color: #94a3b8; font-size: 11px; margin-top: 2px; }
  #copy-box { width: 100%; min-height: 58px; background: #0f172a; color: #e2e8f0; border: 1px solid #334155; border-radius: 6px; padding: 6px; font-family: Consolas, monospace; font-size: 11px; resize: vertical; }
  .badge { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 600; background: #1e3a8a; color: #bfdbfe; }
</style>
</head>
<body>
<div id="viewport-wrap">
  <div id="topbar">
    <span class="brand">TalkToSTEP 3D</span>
    <span class="sub" id="subtitle-text"></span>
    <button class="btn" onclick="setView('iso')">等轴测</button>
    <button class="btn" onclick="setView('front')">主视图</button>
    <button class="btn" onclick="setView('top')">俯视图</button>
    <button class="btn" onclick="setView('left')">左视图</button>
    <button class="btn" onclick="resetView()">重置</button>
  </div>
  <canvas id="c"></canvas>
  <div id="hud">
    <div><strong>操作：</strong>左键拖动旋转 · Shift+拖动平移 · 滚轮缩放 · 单击选中平面/孔位</div>
    <div id="bbox-info"></div>
    <div id="interf-info"></div>
  </div>
</div>

<div id="sidebar">
  <div class="panel">
    <h3>视图控制（CAD Z-up mm）</h3>
    <div class="ctrl-row">
      <label><input type="checkbox" id="chk-orig" checked/> 显示原模型</label>
      <label><input type="checkbox" id="chk-part" checked/> 显示生成件</label>
    </div>
    <div class="ctrl-row">
      <span>原模型透明度</span>
      <input type="range" id="orig-alpha" min="0.1" max="1" step="0.05" value="0.75"/>
    </div>
    <div class="ctrl-row">
      <span>Z 轴剖切上限</span>
      <input type="range" id="z-cut" min="0" max="100" step="1" value="100"/>
      <span id="z-cut-val" style="width:52px;text-align:right;">ALL</span>
    </div>
  </div>

  <div class="panel">
    <h3>已选特征（可一键复制发给 AI Agent）</h3>
    <textarea id="copy-box" readonly placeholder="在左侧 3D 模型上单击平面或孔位，或在下方列表点选..."></textarea>
    <div class="ctrl-row" style="margin-top:6px;">
      <button class="btn primary" onclick="copySelected()">复制给 AI Agent</button>
      <button class="btn" onclick="clearSelected()">清空选中</button>
    </div>
  </div>

  <div class="panel" style="padding-bottom:6px;border-bottom:none;">
    <h3>几何特征列表 <span class="badge" id="el-count">0</span></h3>
    <input id="search" type="text" placeholder="按 ID、plane、hole 或尺寸过滤..."/>
  </div>
  <div id="el-list"></div>
</div>

<script>
const SCENE = __SCENE_JSON__;
document.getElementById("subtitle-text").textContent = SCENE.title + (SCENE.subtitle ? " · " + SCENE.subtitle : "");
document.getElementById("bbox-info").textContent =
  `包围盒(mm): ${SCENE.bbox.size[0].toFixed(2)} × ${SCENE.bbox.size[1].toFixed(2)} × ${SCENE.bbox.size[2].toFixed(2)} | 中心: (${SCENE.bbox.center.map(v=>v.toFixed(1)).join(", ")})`;
if (SCENE.interference) {
  document.getElementById("interf-info").textContent = "干涉检查: " + SCENE.interference;
}

const canvas = document.getElementById("c");
const ctx = canvas.getContext("2d");
const center = SCENE.bbox.center;
const diag = Math.max(Math.hypot(...SCENE.bbox.size), 20);
const zMin = SCENE.bbox.min[2], zMax = SCENE.bbox.max[2];

let yaw = -Math.PI * 0.25, pitch = 0.55, zoom = 1.0, panX = 0, panY = 0;
let showOrig = true, showPart = true, origAlpha = 0.75, zCut = zMax + 1e3;
const selectedIds = new Set(SCENE.meshes.filter(m => m.highlighted).map(m => m.id));
let lastProjectedTris = [];

const elMap = new Map(SCENE.elements.map(e => [e.id, e]));

function resize() {
  const rect = canvas.getBoundingClientRect();
  canvas.width = Math.max(300, Math.floor(rect.width * devicePixelRatio));
  canvas.height = Math.max(300, Math.floor(rect.height * devicePixelRatio));
  render();
}
window.addEventListener("resize", resize);

function setView(mode) {
  panX = 0; panY = 0;
  if (mode === "iso") { yaw = -Math.PI * 0.25; pitch = 0.55; }
  else if (mode === "front") { yaw = 0; pitch = 0; }
  else if (mode === "left") { yaw = Math.PI * 0.5; pitch = 0; }
  else if (mode === "top") { yaw = 0; pitch = Math.PI * 0.499; }
  render();
}
function resetView() { zoom = 1.0; setView("iso"); }

function project(x, y, z) {
  const dx = x - center[0], dy = y - center[1], dz = z - center[2];
  const cy = Math.cos(yaw), sy = Math.sin(yaw);
  const cp = Math.cos(pitch), sp = Math.sin(pitch);
  const rx = dx * cy - dy * sy;
  const ry = dx * sy + dy * cy;
  const rz = dz;
  const sx = rx;
  const sy2 = ry * sp + rz * cp;
  const depth = ry * cp - rz * sp;
  const baseScale = Math.min(canvas.width, canvas.height) * 0.68 / diag * zoom;
  return [canvas.width * 0.5 + panX * devicePixelRatio + sx * baseScale,
          canvas.height * 0.5 + panY * devicePixelRatio - sy2 * baseScale,
          depth];
}

function render() {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const tris = [];
  const ldir = [-0.4, -0.5, 0.75];

  for (const mesh of SCENE.meshes) {
    if (mesh.role === "original" && !showOrig) continue;
    if (mesh.role === "part" && !showPart) continue;
    const v = mesh.v, f = mesh.f;
    const isSel = selectedIds.has(mesh.id);
    for (let i = 0; i < f.length; i += 3) {
      const i0 = f[i] * 3, i1 = f[i + 1] * 3, i2 = f[i + 2] * 3;
      const x0 = v[i0], y0 = v[i0 + 1], z0 = v[i0 + 2];
      const x1 = v[i1], y1 = v[i1 + 1], z1 = v[i1 + 2];
      const x2 = v[i2], y2 = v[i2 + 1], z2 = v[i2 + 2];
      if ((z0 + z1 + z2) / 3 > zCut) continue;

      const p0 = project(x0, y0, z0);
      const p1 = project(x1, y1, z1);
      const p2 = project(x2, y2, z2);
      const depth = (p0[2] + p1[2] + p2[2]) / 3;

      const ux = x1 - x0, uy = y1 - y0, uz = z1 - z0;
      const vx = x2 - x0, vy = y2 - y0, vz = z2 - z0;
      const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      const nlen = Math.hypot(nx, ny, nz) || 1;
      const shade = 0.38 + 0.58 * Math.abs((nx * ldir[0] + ny * ldir[1] + nz * ldir[2]) / nlen);

      let rgb = mesh.role === "part" ? [59, 130, 246] : [148, 163, 184];
      if (isSel) rgb = [245, 158, 11];
      const alpha = (mesh.role === "original" && !isSel) ? origAlpha : 0.96;
      tris.push({
        id: mesh.id,
        role: mesh.role,
        depth,
        p0, p1, p2,
        fill: `rgba(${Math.min(255, (rgb[0]*shade+20)|0)},${Math.min(255, (rgb[1]*shade+20)|0)},${Math.min(255, (rgb[2]*shade+20)|0)},${alpha})`,
        stroke: isSel ? "rgba(251,191,36,0.9)" : "rgba(15,23,42,0.22)"
      });
    }
  }
  tris.sort((a, b) => b.depth - a.depth);
  lastProjectedTris = tris;

  for (const t of tris) {
    ctx.beginPath();
    ctx.moveTo(t.p0[0], t.p0[1]);
    ctx.lineTo(t.p1[0], t.p1[1]);
    ctx.lineTo(t.p2[0], t.p2[1]);
    ctx.closePath();
    ctx.fillStyle = t.fill;
    ctx.fill();
    ctx.strokeStyle = t.stroke;
    ctx.lineWidth = 0.7;
    ctx.stroke();
  }
}

function pointInTri(px, py, a, b, c) {
  const v0x = c[0]-a[0], v0y = c[1]-a[1];
  const v1x = b[0]-a[0], v1y = b[1]-a[1];
  const v2x = px-a[0], v2y = py-a[1];
  const d00 = v0x*v0x + v0y*v0y, d01 = v0x*v1x + v0y*v1y, d02 = v0x*v2x + v0y*v2y;
  const d11 = v1x*v1x + v1y*v1y, d12 = v1x*v2x + v1y*v2y;
  const inv = 1 / ((d00 * d11 - d01 * d01) || 1e-9);
  const u = (d11 * d02 - d01 * d12) * inv;
  const v = (d00 * d12 - d01 * d02) * inv;
  return u >= 0 && v >= 0 && u + v <= 1;
}

let dragging = false, moved = false, lastX = 0, lastY = 0;
canvas.addEventListener("mousedown", e => { dragging = true; moved = false; lastX = e.clientX; lastY = e.clientY; });
window.addEventListener("mouseup", () => { dragging = false; });
window.addEventListener("mousemove", e => {
  if (!dragging) return;
  const dx = e.clientX - lastX, dy = e.clientY - lastY;
  if (Math.hypot(dx, dy) > 2) moved = true;
  lastX = e.clientX; lastY = e.clientY;
  if (e.shiftKey) { panX += dx; panY += dy; }
  else { yaw += dx * 0.01; pitch = Math.max(-Math.PI*0.49, Math.min(Math.PI*0.49, pitch + dy * 0.01)); }
  render();
});
canvas.addEventListener("wheel", e => {
  e.preventDefault();
  zoom = Math.max(0.2, Math.min(8.0, zoom * (e.deltaY > 0 ? 0.9 : 1.1)));
  render();
}, { passive: false });

canvas.addEventListener("click", e => {
  if (moved) return;
  const rect = canvas.getBoundingClientRect();
  const px = (e.clientX - rect.left) * devicePixelRatio;
  const py = (e.clientY - rect.top) * devicePixelRatio;
  for (let i = lastProjectedTris.length - 1; i >= 0; i--) {
    const t = lastProjectedTris[i];
    if (elMap.has(t.id) && pointInTri(px, py, t.p0, t.p1, t.p2)) {
      toggleSelect(t.id);
      return;
    }
  }
});

function toggleSelect(id) {
  if (selectedIds.has(id)) selectedIds.delete(id);
  else selectedIds.add(id);
  syncSidebar();
  render();
}

function clearSelected() {
  selectedIds.clear();
  syncSidebar();
  render();
}

function copySelected() {
  const box = document.getElementById("copy-box");
  box.select();
  navigator.clipboard?.writeText(box.value).catch(() => document.execCommand("copy"));
}

function syncSidebar() {
  const q = document.getElementById("search").value.trim().toLowerCase();
  const list = document.getElementById("el-list");
  list.innerHTML = "";
  const filtered = SCENE.elements.filter(e =>
    !q || e.id.toLowerCase().includes(q) || e.kind.includes(q) || (e.label || "").toLowerCase().includes(q)
  );
  document.getElementById("el-count").textContent = filtered.length;
  for (const e of filtered) {
    const div = document.createElement("div");
    div.className = "el-item" + (selectedIds.has(e.id) ? " selected" : "");
    div.innerHTML = `<div class="el-id">${e.id}</div><div>${e.label || e.kind}</div><div class="el-meta">中心(${e.center.map(n=>n.toFixed(1)).join(", ")}) · 法向(${e.normal.map(n=>n.toFixed(2)).join(", ")})</div>`;
    div.onclick = () => toggleSelect(e.id);
    list.appendChild(div);
  }
  const selList = Array.from(selectedIds).map(id => {
    const e = elMap.get(id);
    return e ? `${e.id} (${e.label}, 中心=${JSON.stringify(e.center)}, 法向=${JSON.stringify(e.normal)})` : id;
  });
  document.getElementById("copy-box").value = selList.length
    ? "选中几何特征 IDs: " + JSON.stringify(Array.from(selectedIds)) + "\\n" + selList.join("\\n")
    : "";
}

document.getElementById("search").addEventListener("input", syncSidebar);
document.getElementById("chk-orig").addEventListener("change", e => { showOrig = e.target.checked; render(); });
document.getElementById("chk-part").addEventListener("change", e => { showPart = e.target.checked; render(); });
document.getElementById("orig-alpha").addEventListener("input", e => { origAlpha = parseFloat(e.target.value); render(); });
document.getElementById("z-cut").addEventListener("input", e => {
  const pct = parseInt(e.target.value, 10);
  if (pct >= 100) { zCut = zMax + 1e3; document.getElementById("z-cut-val").textContent = "ALL"; }
  else { zCut = zMin + (zMax - zMin) * (pct / 100); document.getElementById("z-cut-val").textContent = zCut.toFixed(1); }
  render();
});

syncSidebar();
resize();
</script>
</body>
</html>
"""


def generate_dual_previews(
    *,
    original_glb_path: Path | None,
    part_glb_paths: list[tuple[str, Path]] | None = None,
    elements: list[GeometricElement] | None = None,
    highlight_ids: list[str] | None = None,
    output_dir: Path,
    prefix: str,
    title: str,
    subtitle: str = "",
    interference_summary: str | None = None,
) -> PreviewArtifacts:
    """一次性生成双输出预览：静态四视图标注图（SVG + PNG）与单文件离线 3D 交互 HTML。"""
    groups: list[dict[str, Any]] = []
    if original_glb_path is not None and Path(original_glb_path).is_file():
        groups.extend(_load_glb_groups(Path(original_glb_path), default_role="original"))

    for part_id, p_glb in (part_glb_paths or []):
        if Path(p_glb).is_file():
            loaded_parts = _load_glb_groups(Path(p_glb), default_role="part")
            for idx, item in enumerate(loaded_parts):
                item["id"] = part_id if len(loaded_parts) == 1 else f"{part_id}_{idx + 1}"
            groups.extend(loaded_parts)

    if not groups:
        raise ValueError("未找到可用的三维 GLB 网格，无法生成双输出预览")

    hl_set = set(highlight_ids or [])
    el_list = elements or []
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    svg_path = out_dir / f"{prefix}_preview.svg"
    png_path = out_dir / f"{prefix}_preview.png"
    html_path = out_dir / f"{prefix}_3d_viewer.html"

    saved_svg, saved_png = _build_quad_view_svg_and_png(
        groups=groups,
        elements=el_list,
        highlight_ids=hl_set,
        title=title,
        subtitle=subtitle,
        svg_path=svg_path,
        png_path=png_path,
    )

    scene_data = _serialize_scene_for_html(
        groups=groups,
        elements=el_list,
        highlight_ids=hl_set,
        title=title,
        subtitle=subtitle,
        interference_summary=interference_summary,
    )
    html_text = _OFFLINE_HTML_TEMPLATE.replace("__TITLE__", xml_escape(title)).replace(
        "__SCENE_JSON__",
        json.dumps(scene_data, ensure_ascii=False, separators=(",", ":")),
    )
    html_path.write_text(html_text, encoding="utf-8")

    return PreviewArtifacts(
        static_svg_path=str(saved_svg.resolve()),
        static_png_path=str(saved_png.resolve()) if saved_png else None,
        interactive_html_path=str(html_path.resolve()),
    )
