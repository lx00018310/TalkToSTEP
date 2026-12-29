"""基于 build123d HLR 投影与 ezdxf 的自动 2D 工程零件图生成（DXF 1:1 / SVG / PDF）。"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from xml.sax.saxutils import escape as xml_escape

import build123d as b3d
import ezdxf
from ezdxf.enums import TextEntityAlignment
from reportlab.lib.units import mm as RL_MM
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas as pdf_canvas

from backend.core.step_inspector import bbox_to_model, inspect_step_file, load_cad_shape

PAPER_SIZES_MM: dict[str, tuple[float, float]] = {
    "A4": (297.0, 210.0),  # 横向 A4 (mm)
    "A3": (420.0, 297.0),  # 横向 A3 (mm)
}

STANDARD_SCALES = [1.0, 2.0, 2.5, 5.0, 10.0, 20.0]


@dataclass
class ProjectedPolyline:
    """2D 投影后的单条轮廓折线（原始毫米坐标）。"""

    points: list[tuple[float, float]]
    hidden: bool = False


@dataclass
class ViewProjection:
    """单个正交/等轴测视图的 2D 投影数据（已平移至局部原点 (0, 0) 起算）。"""

    name: str
    title: str
    polylines: list[ProjectedPolyline]
    width: float
    height: float
    raw_min_x: float
    raw_min_y: float


@dataclass
class DrawingBundle:
    """一次 2D 出图产出的全部文件路径与摘要。"""

    dxf_path: Path
    svg_path: Path
    pdf_path: Path
    svg_content: str
    paper_size: Literal["A4", "A3"]
    scale_label: str
    dimensions_summary: dict[str, Any]


def _sample_edge_2d(edge: b3d.Edge) -> list[tuple[float, float]]:
    """将投影后的 2D Edge 采样为精确点列（mm）。"""
    geom_type = str(edge.geom_type).split(".")[-1].upper()
    if geom_type == "LINE":
        p0 = edge.start_point()
        p1 = edge.end_point()
        if math.hypot(p1.X - p0.X, p1.Y - p0.Y) < 1e-5:
            return []
        return [(float(p0.X), float(p0.Y)), (float(p1.X), float(p1.Y))]

    length = float(getattr(edge, "length", 0.0) or 0.0)
    if length < 1e-5:
        return []
    segments = max(16, min(64, math.ceil(length / 1.2)))
    pts: list[tuple[float, float]] = []
    for i in range(segments + 1):
        t = i / segments
        pt = edge.position_at(t)
        pts.append((float(pt.X), float(pt.Y)))
    return pts


def _project_view(
    shape: b3d.Shape,
    name: str,
    title: str,
    viewpoint: tuple[float, float, float],
    up: tuple[float, float, float],
) -> ViewProjection:
    """调用 build123d OCCT HLR 投影生成单个视图的可见实线与隐藏虚线。"""
    if hasattr(shape, "drawing_view"):
        visible_edges, hidden_edges = shape.drawing_view(
            b3d.Vector(*viewpoint),
            up=b3d.Vector(*up),
        )
    else:
        visible_edges, hidden_edges = shape.project_to_viewport(
            b3d.Vector(*viewpoint),
            viewport_up=b3d.Vector(*up),
        )

    raw_polylines: list[ProjectedPolyline] = []
    all_xs: list[float] = []
    all_ys: list[float] = []

    for is_hidden, edge_list in ((False, visible_edges), (True, hidden_edges)):
        for edge in edge_list:
            pts = _sample_edge_2d(edge)
            if len(pts) < 2:
                continue
            raw_polylines.append(ProjectedPolyline(points=pts, hidden=is_hidden))
            for x, y in pts:
                all_xs.append(x)
                all_ys.append(y)

    if not all_xs:
        return ViewProjection(
            name=name,
            title=title,
            polylines=[],
            width=10.0,
            height=10.0,
            raw_min_x=0.0,
            raw_min_y=0.0,
        )

    min_x, max_x = min(all_xs), max(all_xs)
    min_y, max_y = min(all_ys), max(all_ys)

    normalized = [
        ProjectedPolyline(
            points=[(x - min_x, y - min_y) for x, y in pl.points],
            hidden=pl.hidden,
        )
        for pl in raw_polylines
    ]
    return ViewProjection(
        name=name,
        title=title,
        polylines=normalized,
        width=max(max_x - min_x, 1e-3),
        height=max(max_y - min_y, 1e-3),
        raw_min_x=min_x,
        raw_min_y=min_y,
    )


def _select_frame_multiplier(
    req_w: float,
    req_h: float,
    usable_w: float,
    usable_h: float,
) -> float:
    """保持模型空间零件 1:1 真实毫米，按标准比例放大图框以确保完整装入四视图。"""
    needed = max(req_w / max(usable_w, 1.0), req_h / max(usable_h, 1.0), 1.0)
    for scale in STANDARD_SCALES:
        if scale >= needed:
            return scale
    return float(math.ceil(needed))


def _summarize_holes(part_step_path: Path) -> list[dict[str, Any]]:
    """提取零件中的关键圆柱孔，按孔径分组用于工程图摘要与标注。"""
    try:
        insp = inspect_step_file(part_step_path, export_glb_path=None)
    except Exception:
        return []
    groups: dict[float, int] = {}
    for hole in insp.holes:
        if hole.diameter is None:
            continue
        key = round(hole.diameter, 1)
        groups[key] = groups.get(key, 0) + 1
    return [
        {"diameter_mm": dia, "count": cnt, "label": f"{cnt}×Ø{dia:.1f}" if cnt > 1 else f"Ø{dia:.1f}"}
        for dia, cnt in sorted(groups.items())
    ]


def _draw_linear_dim_dxf(
    msp: Any,
    p1: tuple[float, float],
    p2: tuple[float, float],
    offset: float,
    horizontal: bool,
    text: str,
    text_h: float,
) -> None:
    """在 DXF 的 DIM 图层绘制清晰的工程尺寸界线、尺寸线与文字。"""
    ext_over = text_h * 0.6
    if horizontal:
        y_dim = p1[1] + offset
        sign = 1.0 if offset >= 0 else -1.0
        msp.add_line(p1, (p1[0], y_dim + sign * ext_over), dxfattribs={"layer": "DIM"})
        msp.add_line(p2, (p2[0], y_dim + sign * ext_over), dxfattribs={"layer": "DIM"})
        msp.add_line((p1[0], y_dim), (p2[0], y_dim), dxfattribs={"layer": "DIM"})
        msp.add_text(
            text,
            dxfattribs={"layer": "DIM", "height": text_h},
        ).set_placement(
            ((p1[0] + p2[0]) * 0.5, y_dim + text_h * 0.4),
            align=TextEntityAlignment.BOTTOM_CENTER,
        )
    else:
        x_dim = p1[0] + offset
        sign = 1.0 if offset >= 0 else -1.0
        msp.add_line(p1, (x_dim + sign * ext_over, p1[1]), dxfattribs={"layer": "DIM"})
        msp.add_line(p2, (x_dim + sign * ext_over, p2[1]), dxfattribs={"layer": "DIM"})
        msp.add_line((x_dim, p1[1]), (x_dim, p2[1]), dxfattribs={"layer": "DIM"})
        msp.add_text(
            text,
            dxfattribs={"layer": "DIM", "height": text_h, "rotation": 90.0},
        ).set_placement(
            (x_dim - text_h * 0.4, (p1[1] + p2[1]) * 0.5),
            align=TextEntityAlignment.BOTTOM_CENTER,
        )


def generate_2d_drawing(
    part_step_path: Path,
    output_dir: Path,
    title: str = "TalkToSTEP Companion Part",
    paper_size: Literal["A4", "A3"] = "A4",
) -> DrawingBundle:
    """基于 build123d HLR 投影生成三视图 + 等轴测图，输出 1:1 DXF、预览 SVG 与打印 PDF。"""
    step_path = Path(part_step_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    shape = load_cad_shape(step_path)
    bb = bbox_to_model(shape.bounding_box())
    diag = max(math.hypot(bb.size_x, bb.size_y, bb.size_z), 50.0)
    dist = diag * 4.0

    # 将模型先平移至包围盒中心对齐原点做投影，避免远坐标漂移
    cx, cy, cz = bb.center
    centered = shape.moved(b3d.Location((-cx, -cy, -cz)))

    # 标准第一角投影四视图：主视图(-Y)、俯视图(+Z)、左视图(-X)、等轴测图
    front = _project_view(centered, "front", "FRONT (主视图)", (0.0, -dist, 0.0), (0.0, 0.0, 1.0))
    top = _project_view(centered, "top", "TOP (俯视图)", (0.0, 0.0, dist), (0.0, 1.0, 0.0))
    left = _project_view(centered, "left", "LEFT (左视图)", (-dist, 0.0, 0.0), (0.0, 0.0, 1.0))
    iso = _project_view(centered, "iso", "ISO (等轴测)", (dist, -dist, dist * 0.85), (0.0, 0.0, 1.0))

    hole_groups = _summarize_holes(step_path)

    # 计算四视图在 1:1 毫米空间中的总占用宽高与标准图框放大倍数
    paper_w_base, paper_h_base = PAPER_SIZES_MM[paper_size]
    gap = max(22.0, diag * 0.22)
    margin_base = 12.0
    title_block_h_base = 28.0

    left_col_w = max(front.width, top.width)
    right_col_w = max(left.width, iso.width)
    top_row_h = max(front.height, left.height)
    bottom_row_h = max(top.height, iso.height)

    content_w = left_col_w + right_col_w + gap * 2.2
    content_h = top_row_h + bottom_row_h + gap * 2.4

    usable_w_base = paper_w_base - margin_base * 2 - 14.0
    usable_h_base = paper_h_base - margin_base * 2 - title_block_h_base - 14.0
    frame_mult = _select_frame_multiplier(content_w, content_h, usable_w_base, usable_h_base)

    sheet_w = paper_w_base * frame_mult
    sheet_h = paper_h_base * frame_mult
    margin = margin_base * frame_mult
    tb_w = 115.0 * frame_mult
    tb_h = title_block_h_base * frame_mult
    text_h = 3.2 * frame_mult
    scale_label = "1:1" if frame_mult <= 1.001 else f"1:{frame_mult:g}"

    # 计算四个视图在图纸坐标系（左下原点，X 向右，Y 向上）中的左下角坐标
    draw_x0 = margin + 10.0 * frame_mult
    draw_y0 = margin + tb_h + 8.0 * frame_mult
    draw_w = sheet_w - margin * 2 - 20.0 * frame_mult
    draw_h = sheet_h - margin * 2 - tb_h - 14.0 * frame_mult

    # 居中排布四视图：主视图左上、左视图右上（与主视图水平对齐）、俯视图左下（与主视图竖直对齐）、等轴测右下
    x_left_col = draw_x0 + max((draw_w - (left_col_w + right_col_w + gap)) * 0.5, 0.0)
    x_right_col = x_left_col + left_col_w + gap
    y_bottom_row = draw_y0 + max((draw_h - (top_row_h + bottom_row_h + gap)) * 0.5, 0.0)
    y_top_row = y_bottom_row + bottom_row_h + gap

    placements: dict[str, tuple[ViewProjection, float, float]] = {
        "front": (front, x_left_col, y_top_row),
        "left": (left, x_right_col, y_top_row),
        "top": (top, x_left_col, y_bottom_row),
        "iso": (iso, x_right_col, y_bottom_row),
    }

    # =========================
    # 1. 生成 1:1 真实毫米 DXF
    # =========================
    dxf_path = out_dir / "drawing.dxf"
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 4  # 4 = Millimeters
    doc.layers.add("VISIBLE", color=7, linetype="Continuous", lineweight=35)
    doc.layers.add("HIDDEN", color=4, linetype="DASHED", lineweight=18)
    doc.layers.add("CENTER", color=1, linetype="CENTER", lineweight=13)
    doc.layers.add("DIM", color=3, linetype="Continuous", lineweight=18)
    doc.layers.add("BORDER", color=2, linetype="Continuous", lineweight=50)
    msp = doc.modelspace()

    # 外纸边与内图框
    msp.add_lwpolyline([(0, 0), (sheet_w, 0), (sheet_w, sheet_h), (0, sheet_h), (0, 0)], dxfattribs={"layer": "BORDER"})
    msp.add_lwpolyline(
        [
            (margin, margin),
            (sheet_w - margin, margin),
            (sheet_w - margin, sheet_h - margin),
            (margin, sheet_h - margin),
            (margin, margin),
        ],
        dxfattribs={"layer": "BORDER"},
    )

    # 右下角标题栏
    tb_x0 = sheet_w - margin - tb_w
    tb_y0 = margin
    msp.add_lwpolyline(
        [
            (tb_x0, tb_y0),
            (tb_x0 + tb_w, tb_y0),
            (tb_x0 + tb_w, tb_y0 + tb_h),
            (tb_x0, tb_y0 + tb_h),
            (tb_x0, tb_y0),
        ],
        dxfattribs={"layer": "BORDER"},
    )
    msp.add_line((tb_x0, tb_y0 + tb_h * 0.5), (tb_x0 + tb_w, tb_y0 + tb_h * 0.5), dxfattribs={"layer": "BORDER"})
    msp.add_line((tb_x0 + tb_w * 0.58, tb_y0), (tb_x0 + tb_w * 0.58, tb_y0 + tb_h * 0.5), dxfattribs={"layer": "BORDER"})

    today_str = dt.date.today().isoformat()
    hole_note = ", ".join(g["label"] for g in hole_groups[:4]) if hole_groups else "None"
    msp.add_text(
        f"PART: {title}",
        dxfattribs={"layer": "BORDER", "height": text_h * 1.05},
    ).set_placement((tb_x0 + 3.0 * frame_mult, tb_y0 + tb_h * 0.65))
    msp.add_text(
        f"UNIT: mm  SCALE: {scale_label}  {paper_size}  1ST ANGLE",
        dxfattribs={"layer": "BORDER", "height": text_h * 0.78},
    ).set_placement((tb_x0 + 3.0 * frame_mult, tb_y0 + tb_h * 0.18))
    msp.add_text(
        f"TalkToSTEP  {today_str}",
        dxfattribs={"layer": "BORDER", "height": text_h * 0.75},
    ).set_placement((tb_x0 + tb_w * 0.60, tb_y0 + tb_h * 0.18))

    # 绘制四个视图轮廓与隐藏线
    for view, ox, oy in placements.values():
        for pl in view.polylines:
            layer = "HIDDEN" if pl.hidden else "VISIBLE"
            pts = [(ox + x, oy + y) for x, y in pl.points]
            if len(pts) == 2:
                msp.add_line(pts[0], pts[1], dxfattribs={"layer": layer})
            else:
                msp.add_lwpolyline(pts, dxfattribs={"layer": layer})
        # 视图标题
        msp.add_text(
            view.title,
            dxfattribs={"layer": "DIM", "height": text_h * 0.85},
        ).set_placement((ox, oy - text_h * 1.9))

    # 主视图外包围盒总长 (X) 与总高 (Z) 标注
    dim_off = 6.5 * frame_mult
    _, fx, fy = placements["front"]
    _draw_linear_dim_dxf(msp, (fx, fy + front.height), (fx + front.width, fy + front.height), dim_off, True, f"{bb.size_x:.2f}", text_h)
    _draw_linear_dim_dxf(msp, (fx, fy), (fx, fy + front.height), -dim_off, False, f"{bb.size_z:.2f}", text_h)

    # 俯视图总宽 (Y) 标注
    _, tx, ty = placements["top"]
    _draw_linear_dim_dxf(msp, (tx, ty), (tx, ty + top.height), -dim_off, False, f"{bb.size_y:.2f}", text_h)

    # 左下角技术要求与关键孔径摘要
    note_y = margin + 4.0 * frame_mult
    msp.add_text(
        f"BBOX(mm): X={bb.size_x:.2f}  Y={bb.size_y:.2f}  Z={bb.size_z:.2f}  |  HOLES: {hole_note}",
        dxfattribs={"layer": "DIM", "height": text_h * 0.82},
    ).set_placement((margin + 4.0 * frame_mult, note_y))

    doc.saveas(str(dxf_path))

    # =========================
    # 2. 生成前端预览用高清 SVG
    # =========================
    svg_path = out_dir / "drawing.svg"
    svg_lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {sheet_w:.2f} {sheet_h:.2f}" width="{sheet_w:.2f}" height="{sheet_h:.2f}">',
        '<rect x="0" y="0" width="100%" height="100%" fill="#ffffff"/>',
        (
            "<style>"
            f".border {{ fill:none; stroke:#1e293b; stroke-width:{0.45 * frame_mult:.3f}; }}"
            f".visible {{ fill:none; stroke:#0f172a; stroke-width:{0.38 * frame_mult:.3f}; stroke-linecap:round; stroke-linejoin:round; }}"
            f".hidden {{ fill:none; stroke:#2563eb; stroke-width:{0.22 * frame_mult:.3f}; stroke-dasharray:{2.2 * frame_mult:.2f},{1.4 * frame_mult:.2f}; }}"
            f".dim {{ fill:none; stroke:#059669; stroke-width:{0.22 * frame_mult:.3f}; }}"
            f'.txt {{ font-family:"Segoe UI","Microsoft YaHei",sans-serif; fill:#0f172a; font-size:{text_h:.2f}px; }}'
            f'.dimtxt {{ font-family:"Segoe UI","Microsoft YaHei",sans-serif; fill:#047857; font-size:{text_h * 0.92:.2f}px; font-weight:600; }}'
            "</style>"
        ),
    ]

    def sy(y_cad: float) -> float:
        return sheet_h - y_cad

    # 外框与内框
    svg_lines.append(f'<rect class="border" x="{margin:.2f}" y="{margin:.2f}" width="{sheet_w - 2 * margin:.2f}" height="{sheet_h - 2 * margin:.2f}"/>')
    svg_lines.append(f'<rect class="border" x="{tb_x0:.2f}" y="{sy(tb_y0 + tb_h):.2f}" width="{tb_w:.2f}" height="{tb_h:.2f}"/>')
    svg_lines.append(
        f'<line class="border" x1="{tb_x0:.2f}" y1="{sy(tb_y0 + tb_h * 0.5):.2f}" x2="{tb_x0 + tb_w:.2f}" y2="{sy(tb_y0 + tb_h * 0.5):.2f}"/>'
    )
    svg_lines.append(
        f'<line class="border" x1="{tb_x0 + tb_w * 0.58:.2f}" y1="{sy(tb_y0):.2f}" x2="{tb_x0 + tb_w * 0.58:.2f}" y2="{sy(tb_y0 + tb_h * 0.5):.2f}"/>'
    )
    svg_lines.append(
        f'<text class="txt" x="{tb_x0 + 3.0 * frame_mult:.2f}" y="{sy(tb_y0 + tb_h * 0.64):.2f}">{xml_escape(title)}</text>'
    )
    svg_lines.append(
        f'<text class="txt" x="{tb_x0 + 3.0 * frame_mult:.2f}" y="{sy(tb_y0 + tb_h * 0.16):.2f}">单位:mm · 比例 {scale_label} · {paper_size}</text>'
    )
    svg_lines.append(
        f'<text class="txt" x="{tb_x0 + tb_w * 0.60:.2f}" y="{sy(tb_y0 + tb_h * 0.16):.2f}">TalkToSTEP {today_str}</text>'
    )

    for view, ox, oy in placements.values():
        for pl in view.polylines:
            cls = "hidden" if pl.hidden else "visible"
            pts_str = " ".join(f"{ox + x:.2f},{sy(oy + y):.2f}" for x, y in pl.points)
            svg_lines.append(f'<polyline class="{cls}" points="{pts_str}"/>')
        svg_lines.append(
            f'<text class="dimtxt" x="{ox:.2f}" y="{sy(oy - text_h * 1.9):.2f}">{xml_escape(view.title)}</text>'
        )

    # SVG 尺寸标注：主视图总长 X、总高 Z，俯视图总宽 Y
    # 1) 总长 X
    yd = fy + front.height + dim_off
    svg_lines.append(f'<line class="dim" x1="{fx:.2f}" y1="{sy(fy + front.height):.2f}" x2="{fx:.2f}" y2="{sy(yd + text_h * 0.5):.2f}"/>')
    svg_lines.append(f'<line class="dim" x1="{fx + front.width:.2f}" y1="{sy(fy + front.height):.2f}" x2="{fx + front.width:.2f}" y2="{sy(yd + text_h * 0.5):.2f}"/>')
    svg_lines.append(f'<line class="dim" x1="{fx:.2f}" y1="{sy(yd):.2f}" x2="{fx + front.width:.2f}" y2="{sy(yd):.2f}"/>')
    svg_lines.append(f'<text class="dimtxt" text-anchor="middle" x="{fx + front.width * 0.5:.2f}" y="{sy(yd + text_h * 0.4):.2f}">L = {bb.size_x:.2f} mm</text>')

    # 2) 总高 Z
    xd = fx - dim_off
    svg_lines.append(f'<line class="dim" x1="{fx:.2f}" y1="{sy(fy):.2f}" x2="{xd - text_h * 0.5:.2f}" y2="{sy(fy):.2f}"/>')
    svg_lines.append(f'<line class="dim" x1="{fx:.2f}" y1="{sy(fy + front.height):.2f}" x2="{xd - text_h * 0.5:.2f}" y2="{sy(fy + front.height):.2f}"/>')
    svg_lines.append(f'<line class="dim" x1="{xd:.2f}" y1="{sy(fy):.2f}" x2="{xd:.2f}" y2="{sy(fy + front.height):.2f}"/>')
    svg_lines.append(
        f'<text class="dimtxt" text-anchor="middle" transform="rotate(-90 {xd - text_h * 0.5:.2f} {sy(fy + front.height * 0.5):.2f})" '
        f'x="{xd - text_h * 0.5:.2f}" y="{sy(fy + front.height * 0.5):.2f}">H = {bb.size_z:.2f} mm</text>'
    )

    # 3) 总宽 Y
    xd_t = tx - dim_off
    svg_lines.append(f'<line class="dim" x1="{tx:.2f}" y1="{sy(ty):.2f}" x2="{xd_t - text_h * 0.5:.2f}" y2="{sy(ty):.2f}"/>')
    svg_lines.append(f'<line class="dim" x1="{tx:.2f}" y1="{sy(ty + top.height):.2f}" x2="{xd_t - text_h * 0.5:.2f}" y2="{sy(ty + top.height):.2f}"/>')
    svg_lines.append(f'<line class="dim" x1="{xd_t:.2f}" y1="{sy(ty):.2f}" x2="{xd_t:.2f}" y2="{sy(ty + top.height):.2f}"/>')
    svg_lines.append(
        f'<text class="dimtxt" text-anchor="middle" transform="rotate(-90 {xd_t - text_h * 0.5:.2f} {sy(ty + top.height * 0.5):.2f})" '
        f'x="{xd_t - text_h * 0.5:.2f}" y="{sy(ty + top.height * 0.5):.2f}">W = {bb.size_y:.2f} mm</text>'
    )

    # 左下角总尺寸与孔位说明
    svg_lines.append(
        f'<text class="dimtxt" x="{margin + 4.0 * frame_mult:.2f}" y="{sy(note_y):.2f}">'
        f'外形总尺寸(mm): {bb.size_x:.2f} × {bb.size_y:.2f} × {bb.size_z:.2f} | 关键孔位: {xml_escape(hole_note)}'
        f'</text>'
    )
    svg_lines.append("</svg>")
    svg_content = "\n".join(svg_lines)
    svg_path.write_text(svg_content, encoding="utf-8")

    # =========================
    # 3. 生成可打印矢量 PDF
    # =========================
    pdf_path = out_dir / "drawing.pdf"
    page_w_pt = paper_w_base * RL_MM
    page_h_pt = paper_h_base * RL_MM
    scale_to_pdf = RL_MM / frame_mult

    c = pdf_canvas.Canvas(str(pdf_path), pagesize=(page_w_pt, page_h_pt))
    c.setTitle(f"TalkToSTEP - {title}")

    # 外框、内图框与标题栏
    c.setStrokeColorRGB(0.12, 0.16, 0.23)
    c.setLineWidth(1.0)
    c.rect(
        margin * scale_to_pdf,
        margin * scale_to_pdf,
        (sheet_w - 2 * margin) * scale_to_pdf,
        (sheet_h - 2 * margin) * scale_to_pdf,
    )
    c.rect(tb_x0 * scale_to_pdf, tb_y0 * scale_to_pdf, tb_w * scale_to_pdf, tb_h * scale_to_pdf)
    c.line(
        tb_x0 * scale_to_pdf,
        (tb_y0 + tb_h * 0.5) * scale_to_pdf,
        (tb_x0 + tb_w) * scale_to_pdf,
        (tb_y0 + tb_h * 0.5) * scale_to_pdf,
    )
    c.line(
        (tb_x0 + tb_w * 0.58) * scale_to_pdf,
        tb_y0 * scale_to_pdf,
        (tb_x0 + tb_w * 0.58) * scale_to_pdf,
        (tb_y0 + tb_h * 0.5) * scale_to_pdf,
    )

    # 注册内置简体中文 CID 字体，确保 PDF 标题栏可完整渲染中文零件名称
    pdf_title_font = "Helvetica-Bold"
    pdf_title_text = title.encode("ascii", errors="ignore").decode("ascii").strip() or "TalkToSTEP Companion Part"
    try:
        if "STSong-Light" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        pdf_title_font = "STSong-Light"
        pdf_title_text = title
    except (KeyError, ValueError, OSError):
        pass

    c.setFont(pdf_title_font, 9)
    c.drawString((tb_x0 + 3.0 * frame_mult) * scale_to_pdf, (tb_y0 + tb_h * 0.65) * scale_to_pdf, f"PART: {pdf_title_text}")
    c.setFont("Helvetica", 7.5)
    c.drawString(
        (tb_x0 + 3.0 * frame_mult) * scale_to_pdf,
        (tb_y0 + tb_h * 0.18) * scale_to_pdf,
        f"UNIT: mm | SCALE: {scale_label} | {paper_size} | 1ST ANGLE",
    )
    c.drawString(
        (tb_x0 + tb_w * 0.60) * scale_to_pdf,
        (tb_y0 + tb_h * 0.18) * scale_to_pdf,
        f"TalkToSTEP {today_str}",
    )

    for view, ox, oy in placements.values():
        for pl in view.polylines:
            if pl.hidden:
                c.setStrokeColorRGB(0.15, 0.39, 0.92)
                c.setDash(3, 2)
                c.setLineWidth(0.55)
            else:
                c.setStrokeColorRGB(0.06, 0.09, 0.16)
                c.setDash()
                c.setLineWidth(0.9)
            path_obj = c.beginPath()
            p0 = pl.points[0]
            path_obj.moveTo((ox + p0[0]) * scale_to_pdf, (oy + p0[1]) * scale_to_pdf)
            for px, py in pl.points[1:]:
                path_obj.lineTo((ox + px) * scale_to_pdf, (oy + py) * scale_to_pdf)
            c.drawPath(path_obj, stroke=1, fill=0)

        c.setDash()
        c.setFillColorRGB(0.02, 0.47, 0.34)
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(ox * scale_to_pdf, (oy - text_h * 1.9) * scale_to_pdf, view.name.upper())

    c.setFillColorRGB(0.02, 0.47, 0.34)
    c.setFont("Helvetica", 7.5)
    c.drawString(
        (margin + 4.0 * frame_mult) * scale_to_pdf,
        note_y * scale_to_pdf,
        f"BBOX(mm): L={bb.size_x:.2f}  W={bb.size_y:.2f}  H={bb.size_z:.2f}  |  HOLES: {hole_note}",
    )
    c.showPage()
    c.save()

    dimensions_summary = {
        "size_x_mm": round(bb.size_x, 2),
        "size_y_mm": round(bb.size_y, 2),
        "size_z_mm": round(bb.size_z, 2),
        "hole_count": sum(g["count"] for g in hole_groups),
        "hole_groups": hole_groups,
        "views": {
            "front_edges": len(front.polylines),
            "top_edges": len(top.polylines),
            "left_edges": len(left.polylines),
            "iso_edges": len(iso.polylines),
        },
    }

    return DrawingBundle(
        dxf_path=dxf_path,
        svg_path=svg_path,
        pdf_path=pdf_path,
        svg_content=svg_content,
        paper_size=paper_size,
        scale_label=scale_label,
        dimensions_summary=dimensions_summary,
    )
