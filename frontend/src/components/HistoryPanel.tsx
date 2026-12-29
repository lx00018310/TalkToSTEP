import React, { useState } from "react";
import { CheckCircle2, Code2, History, RotateCcw, ShieldAlert } from "lucide-react";
import type { VersionRecord } from "../types/cad";

interface HistoryPanelProps {
  versions: VersionRecord[];
  activeVersionId: string | null;
  loading: boolean;
  onRollback: (versionId: string) => void;
}

export const HistoryPanel: React.FC<HistoryPanelProps> = ({
  versions,
  activeVersionId,
  loading,
  onRollback,
}) => {
  const [expandedCodeId, setExpandedCodeId] = useState<string | null>(null);

  if (versions.length === 0) {
    return (
      <div className="card">
        <div className="card-title">
          <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <History size={14} />
            历史生成版本
          </span>
        </div>
        <div className="muted">尚未生成配套零件。确认工程参数后，每次生成的脚本与模型都会在此留档，支持一键回退。</div>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {versions.map((ver) => {
        const isActive = ver.version_id === activeVersionId;
        const expanded = expandedCodeId === ver.version_id;
        return (
          <div
            key={ver.version_id}
            className="card"
            style={{ borderColor: isActive ? "var(--accent)" : undefined }}
          >
            <div className="card-title">
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <strong>{ver.version_id}</strong>
                <span>{ver.params.part_name}</span>
                {isActive && <span className="badge badge-info">当前激活</span>}
              </div>
              <span
                className={`badge ${ver.interference.has_interference ? "badge-danger" : "badge-ok"}`}
              >
                {ver.interference.has_interference ? (
                  <>
                    <ShieldAlert size={12} />
                    干涉 {ver.interference.interference_volume_mm3.toFixed(1)} mm³
                  </>
                ) : (
                  <>
                    <CheckCircle2 size={12} />
                    零干涉
                  </>
                )}
              </span>
            </div>

            <div className="muted">
              模式: {ver.mode_used} · 尝试 {ver.attempts.length} 次 · 外形{" "}
              {ver.part_bbox.size_x.toFixed(1)} × {ver.part_bbox.size_y.toFixed(1)} ×{" "}
              {ver.part_bbox.size_z.toFixed(1)} mm
            </div>
            <div className="muted">{ver.interference.summary}</div>

            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {!isActive && (
                <button
                  className="btn btn-sm btn-primary"
                  disabled={loading}
                  onClick={() => onRollback(ver.version_id)}
                >
                  <RotateCcw size={12} />
                  回退到此版本
                </button>
              )}
              <button
                className="btn btn-sm"
                onClick={() => setExpandedCodeId(expanded ? null : ver.version_id)}
              >
                <Code2 size={12} />
                {expanded ? "收起脚本" : "查看 build123d 脚本"}
              </button>
            </div>

            {expanded && <pre className="code-block">{ver.code}</pre>}
          </div>
        );
      })}
    </div>
  );
};
