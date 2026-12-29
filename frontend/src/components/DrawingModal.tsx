import React, { useState } from "react";
import { Download, FileArchive, X } from "lucide-react";
import type { DrawingExportResponse } from "../types/cad";

interface DrawingModalProps {
  drawing: DrawingExportResponse;
  loading: boolean;
  onChangePaperSize: (paperSize: "A4" | "A3") => void;
  onClose: () => void;
}

export const DrawingModal: React.FC<DrawingModalProps> = ({
  drawing,
  loading,
  onChangePaperSize,
  onClose,
}) => {
  const [zoom, setZoom] = useState(100);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <strong>2D 工程零件图与 3D 导出 ({drawing.version_id})</strong>
            <span className="badge badge-info">
              {drawing.paper_size} · 比例 {drawing.scale_label}
            </span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              className={`btn btn-sm ${drawing.paper_size === "A4" ? "btn-primary" : ""}`}
              disabled={loading}
              onClick={() => onChangePaperSize("A4")}
            >
              A4 图框
            </button>
            <button
              className={`btn btn-sm ${drawing.paper_size === "A3" ? "btn-primary" : ""}`}
              disabled={loading}
              onClick={() => onChangePaperSize("A3")}
            >
              A3 图框
            </button>
            <button className="btn btn-sm" onClick={() => setZoom((z) => Math.max(60, z - 20))}>
              -
            </button>
            <span className="muted">{zoom}%</span>
            <button className="btn btn-sm" onClick={() => setZoom((z) => Math.min(240, z + 20))}>
              +
            </button>
            <button className="btn btn-sm" onClick={onClose}>
              <X size={14} />
              关闭
            </button>
          </div>
        </div>

        <div className="modal-body">
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <a className="btn btn-primary btn-sm" href={drawing.bundle_zip_url} download>
              <FileArchive size={14} />
              一键打包下载 (.zip)
            </a>
            <a className="btn btn-sm" href={drawing.dxf_url} download>
              <Download size={14} />
              下载 DXF (1:1)
            </a>
            <a className="btn btn-sm" href={drawing.svg_url} download>
              <Download size={14} />
              下载 SVG
            </a>
            <a className="btn btn-sm" href={drawing.pdf_url} download>
              <Download size={14} />
              下载 PDF
            </a>
            <a className="btn btn-sm" href={drawing.part_step_url} download>
              <Download size={14} />
              新零件 STEP
            </a>
            <a className="btn btn-sm" href={drawing.assembly_step_url} download>
              <Download size={14} />
              装配体 STEP
            </a>
          </div>

          <div className="svg-stage">
            <div
              style={{
                width: `${zoom}%`,
                transition: "width 0.12s ease",
              }}
              dangerouslySetInnerHTML={{ __html: drawing.svg_content }}
            />
          </div>

          <div className="muted">
            外形总尺寸:{" "}
            {String(drawing.dimensions_summary.size_x_mm ?? "-")} ×{" "}
            {String(drawing.dimensions_summary.size_y_mm ?? "-")} ×{" "}
            {String(drawing.dimensions_summary.size_z_mm ?? "-")} mm · 识别圆孔数:{" "}
            {String(drawing.dimensions_summary.hole_count ?? 0)}
          </div>
        </div>
      </div>
    </div>
  );
};
