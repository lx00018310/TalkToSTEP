import React, { useState } from "react";
import { Code2, Play } from "lucide-react";
import type { EngineeringParams } from "../types/cad";

interface ParamFormProps {
  params: EngineeringParams;
  reasoning: string;
  warnings: string[];
  modeUsed: "llm" | "parametric_template";
  llmConfigured: boolean;
  loading: boolean;
  onChange: (next: EngineeringParams) => void;
  onGenerate: (customCode?: string | null) => void;
}

export const ParamForm: React.FC<ParamFormProps> = ({
  params,
  reasoning,
  warnings,
  modeUsed,
  llmConfigured,
  loading,
  onChange,
  onGenerate,
}) => {
  const [showJson, setShowJson] = useState(false);
  const [showCustomCode, setShowCustomCode] = useState(false);
  const [customCode, setCustomCode] = useState("");

  const update = <K extends keyof EngineeringParams>(key: K, value: EngineeringParams[K]) => {
    onChange({ ...params, [key]: value });
  };

  return (
    <div className="card">
      <div className="card-title">
        <span>2. 工程参数确认与微调</span>
        <span className={`badge ${modeUsed === "llm" ? "badge-info" : "badge-warn"}`}>
          {modeUsed === "llm" ? "LLM 解析" : "参数化模板"}
        </span>
      </div>

      {reasoning && <div className="muted">{reasoning}</div>}
      {warnings.map((w, idx) => (
        <div key={idx} className="badge badge-warn" style={{ alignSelf: "flex-start" }}>
          {w}
        </div>
      ))}

      <div className="form-grid">
        <div className="field">
          <label>零件名称</label>
          <input
            className="input"
            value={params.part_name}
            onChange={(e) => update("part_name", e.target.value)}
          />
        </div>
        <div className="field">
          <label>基础构型</label>
          <select
            className="select"
            value={params.part_type}
            onChange={(e) =>
              update("part_type", e.target.value as EngineeringParams["part_type"])
            }
          >
            <option value="l_bracket">L 型安装支架</option>
            <option value="adapter_plate">过渡转接板</option>
            <option value="flange_collar">法兰固定套板</option>
            <option value="custom">自定义 (需 LLM)</option>
          </select>
        </div>

        <div className="field">
          <label>主体板厚 (mm)</label>
          <input
            className="input"
            type="number"
            step="0.5"
            min="1"
            value={params.thickness_mm}
            onChange={(e) => update("thickness_mm", Number(e.target.value) || 1)}
          />
        </div>
        <div className="field">
          <label>底板延伸长度 (mm)</label>
          <input
            className="input"
            type="number"
            step="1"
            min="0"
            value={params.flange_extension_mm}
            onChange={(e) => update("flange_extension_mm", Number(e.target.value) || 0)}
          />
        </div>

        <div className="field">
          <label>延伸方向 (CAD Z-up)</label>
          <select
            className="select"
            value={params.extend_direction}
            onChange={(e) =>
              update("extend_direction", e.target.value as EngineeringParams["extend_direction"])
            }
          >
            <option value="-X">-X (左)</option>
            <option value="+X">+X (右)</option>
            <option value="-Y">-Y (前)</option>
            <option value="+Y">+Y (后)</option>
            <option value="-Z">-Z (下)</option>
            <option value="+Z">+Z (上)</option>
          </select>
        </div>
        <div className="field">
          <label>装配面间隙 (mm)</label>
          <input
            className="input"
            type="number"
            step="0.1"
            min="0"
            value={params.clearance_mm}
            onChange={(e) => update("clearance_mm", Math.max(0, Number(e.target.value)))}
          />
        </div>

        <div className="field">
          <label>安装孔余量 (mm)</label>
          <input
            className="input"
            type="number"
            step="0.1"
            min="0"
            value={params.mount_hole_clearance_mm}
            onChange={(e) => update("mount_hole_clearance_mm", Math.max(0, Number(e.target.value)))}
          />
        </div>
        <div className="field">
          <label>底板腰型孔数量</label>
          <input
            className="input"
            type="number"
            step="1"
            min="0"
            max="12"
            value={params.base_slot_count}
            onChange={(e) => update("base_slot_count", Math.max(0, Math.round(Number(e.target.value))))}
          />
        </div>

        <div className="field">
          <label>底板孔宽/直径 (mm)</label>
          <input
            className="input"
            type="number"
            step="0.2"
            min="1.5"
            value={params.base_slot_diameter_mm}
            onChange={(e) => update("base_slot_diameter_mm", Number(e.target.value) || 6.6)}
          />
        </div>
        <div className="field">
          <label>腰型孔总长 (mm)</label>
          <input
            className="input"
            type="number"
            step="1"
            min="0"
            value={params.base_slot_length_mm}
            onChange={(e) => update("base_slot_length_mm", Math.max(0, Number(e.target.value)))}
          />
        </div>

        <div className="field">
          <label>拐角加强筋厚 (mm)</label>
          <input
            className="input"
            type="number"
            step="0.5"
            min="0"
            value={params.rib_thickness_mm}
            onChange={(e) => update("rib_thickness_mm", Math.max(0, Number(e.target.value)))}
          />
        </div>
        <div className="field">
          <label>外轮廓圆角 (mm)</label>
          <input
            className="input"
            type="number"
            step="0.5"
            min="0"
            value={params.fillet_radius_mm}
            onChange={(e) => update("fillet_radius_mm", Math.max(0, Number(e.target.value)))}
          />
        </div>
      </div>

      <div className="field">
        <label>建模执行模式</label>
        <select
          className="select"
          value={params.design_mode}
          onChange={(e) =>
            update("design_mode", e.target.value as EngineeringParams["design_mode"])
          }
        >
          <option value="parametric_template">确定性参数化模板 (本地 build123d)</option>
          <option value="llm" disabled={!llmConfigured}>
            LLM 生成 build123d + 3 次自愈重试 {llmConfigured ? "" : "(未配置 Key)"}
          </option>
        </select>
      </div>

      <div style={{ display: "flex", gap: 6 }}>
        <button type="button" className="btn btn-sm" onClick={() => setShowJson((v) => !v)}>
          {showJson ? "隐藏参数 JSON" : "查看参数 JSON"}
        </button>
        <button type="button" className="btn btn-sm" onClick={() => setShowCustomCode((v) => !v)}>
          <Code2 size={13} />
          {showCustomCode ? "关闭自定义脚本" : "手动脚本模式"}
        </button>
      </div>

      {showJson && <pre className="code-block">{JSON.stringify(params, null, 2)}</pre>}

      {showCustomCode && (
        <div className="field">
          <label>自定义 build123d 脚本（最终实体赋值给变量 result）</label>
          <textarea
            className="textarea"
            style={{ fontFamily: "Consolas, monospace", minHeight: 120 }}
            placeholder="留空则按上方参数自动生成代码..."
            value={customCode}
            onChange={(e) => setCustomCode(e.target.value)}
          />
        </div>
      )}

      <button
        type="button"
        className="btn btn-primary"
        disabled={loading}
        onClick={() => onGenerate(showCustomCode && customCode.trim() ? customCode : null)}
      >
        <Play size={14} />
        {loading ? "沙箱建模与干涉检查中..." : "确认参数并生成 3D 配套件"}
      </button>
    </div>
  );
};
