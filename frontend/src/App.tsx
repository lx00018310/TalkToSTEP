import React, { useEffect, useMemo, useRef, useState } from "react";
import { Box, CheckCircle2, FileCode2, FileDown, ShieldAlert, Upload } from "lucide-react";
import {
  connectProgressSocket,
  exportDrawing,
  fetchHistory,
  generateCompanionPart,
  loadSampleSession,
  planEngineeringParams,
  rollbackVersion,
  uploadStepFile,
} from "./api/client";
import { DrawingModal } from "./components/DrawingModal";
import { HistoryPanel } from "./components/HistoryPanel";
import { ParamForm } from "./components/ParamForm";
import { Viewport3D } from "./components/Viewport3D";
import { VoiceInput } from "./components/VoiceInput";
import type {
  DrawingExportResponse,
  EngineeringParams,
  PlanResponse,
  SessionCreateResponse,
  VersionRecord,
  WsProgressEvent,
} from "./types/cad";

export const App: React.FC = () => {
  const [session, setSession] = useState<SessionCreateResponse | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [prompt, setPrompt] = useState(
    "基于选中的安装面和4个孔，做一个8mm厚的L型安装支架，底板往-X延伸60mm，底板打2个M6腰型孔，拐角加5mm加强筋。",
  );
  const [preferMode, setPreferMode] = useState<"auto" | "llm" | "parametric_template">("auto");
  const [planResult, setPlanResult] = useState<PlanResponse | null>(null);
  const [paramsDraft, setParamsDraft] = useState<EngineeringParams | null>(null);
  const [versions, setVersions] = useState<VersionRecord[]>([]);
  const [activeVersionId, setActiveVersionId] = useState<string | null>(null);
  const [drawing, setDrawing] = useState<DrawingExportResponse | null>(null);
  const [rightTab, setRightTab] = useState<"design" | "history">("design");
  const [progressLogs, setProgressLogs] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  const activeVersion = useMemo(
    () => versions.find((v) => v.version_id === activeVersionId) ?? null,
    [versions, activeVersionId],
  );

  // 建立 WebSocket 实时接收建模进度与自愈日志
  useEffect(() => {
    if (!session) return;
    const ws = connectProgressSocket(session.session_id, (evt: WsProgressEvent) => {
      const prefix = evt.stage ? `[${evt.stage}] ` : "";
      setProgressLogs((prev) => [...prev.slice(-30), `${prefix}${evt.message}`]);
    });
    wsRef.current = ws;
    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [session?.session_id]);

  const applyNewSession = (res: SessionCreateResponse) => {
    setSession(res);
    setPlanResult(null);
    setParamsDraft(null);
    setVersions([]);
    setActiveVersionId(null);
    setDrawing(null);
    setError(null);
    setProgressLogs([`已加载模型 ${res.source_filename}（${res.inspection.planes.length} 个平面，${res.inspection.holes.length} 个圆柱孔）`]);
    setSelectedIds([]);
  };

  const handleUploadFile = async (file: File) => {
    setBusy(true);
    setError(null);
    try {
      const res = await uploadStepFile(file);
      applyNewSession(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "文件上传与解析失败");
    } finally {
      setBusy(false);
    }
  };

  const handleLoadSample = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await loadSampleSession("nema17_motor");
      applyNewSession(res);
      // 自动预选前安装平面与 4 个安装孔以便用户快速体验（用户也可随时在 3D 中点击增删）
      const topPlane = res.inspection.planes.find((p) => p.normal[2] > 0.95 && p.center[2] > 10);
      const mountHoles = res.inspection.holes.filter(
        (h) => h.is_internal && h.diameter !== null && h.diameter !== undefined && h.diameter <= 6.0,
      );
      const preset = [
        ...(topPlane ? [topPlane.id] : []),
        ...mountHoles.slice(0, 4).map((h) => h.id),
      ];
      if (preset.length > 0) {
        setSelectedIds(preset);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载内置样例失败");
    } finally {
      setBusy(false);
    }
  };

  const toggleSelect = (elementId: string) => {
    setSelectedIds((prev) =>
      prev.includes(elementId) ? prev.filter((id) => id !== elementId) : [...prev, elementId],
    );
  };

  const handlePlan = async () => {
    if (!session) return;
    setBusy(true);
    setError(null);
    try {
      const res = await planEngineeringParams(session.session_id, prompt, selectedIds, preferMode);
      setPlanResult(res);
      setParamsDraft(res.params);
      setProgressLogs((prev) => [
        ...prev,
        `工程参数解析完成（模式: ${res.mode_used}，待确认后生成 3D）`,
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "参数解析失败");
    } finally {
      setBusy(false);
    }
  };

  const handleGenerate = async (customCode?: string | null) => {
    if (!session || !paramsDraft) return;
    setBusy(true);
    setError(null);
    try {
      const ver = await generateCompanionPart(session.session_id, {
        prompt,
        selected_element_ids: selectedIds,
        params: paramsDraft,
        custom_code: customCode,
      });
      const hist = await fetchHistory(session.session_id);
      setVersions(hist.versions);
      setActiveVersionId(hist.active_version_id ?? ver.version_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "建模生成失败");
    } finally {
      setBusy(false);
    }
  };

  const handleRollback = async (versionId: string) => {
    if (!session) return;
    setBusy(true);
    setError(null);
    try {
      const ver = await rollbackVersion(session.session_id, versionId);
      setActiveVersionId(ver.version_id);
      setParamsDraft(ver.params);
      setProgressLogs((prev) => [...prev, `已回退至历史版本 ${ver.version_id}`]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "版本回退失败");
    } finally {
      setBusy(false);
    }
  };

  const handleExportDrawing = async (paperSize: "A4" | "A3" = "A4") => {
    if (!session || !activeVersion) return;
    setBusy(true);
    setError(null);
    try {
      const res = await exportDrawing(
        session.session_id,
        activeVersion.version_id,
        paperSize,
        activeVersion.params.part_name,
      );
      setDrawing(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "生成 2D 工程图失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <Box size={18} color="#38bdf8" />
          <span>TalkToSTEP</span>
          <span className="brand-tag">无头 OCCT · Z-up 毫米</span>
        </div>

        <div className="topbar-actions">
          <input
            ref={fileInputRef}
            type="file"
            accept=".step,.stp,.iges,.igs"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) handleUploadFile(f);
            }}
          />
          <button
            className="btn btn-sm"
            disabled={busy}
            onClick={() => fileInputRef.current?.click()}
          >
            <Upload size={14} />
            导入 STEP / IGES
          </button>
          <button className="btn btn-sm" disabled={busy} onClick={handleLoadSample}>
            <FileCode2 size={14} />
            加载 42 步进电机样例
          </button>
          {activeVersion && (
            <button
              className="btn btn-primary btn-sm"
              disabled={busy}
              onClick={() => handleExportDrawing("A4")}
            >
              <FileDown size={14} />
              生成零件图与导出 ({activeVersion.version_id})
            </button>
          )}
        </div>
      </header>

      <div className="main-layout">
        {/* 左侧栏：原模型拓扑特征清单 */}
        <aside className="sidebar">
          <div className="scroll-area">
            {!session ? (
              <div className="card">
                <div className="card-title">原模型几何特征</div>
                <div className="muted">
                  导入 `.step` / `.stp` / `.iges` 文件，或点击顶部加载内置 42 步进电机标准件，系统将自动提取所有平面与圆柱孔坐标。
                </div>
              </div>
            ) : (
              <>
                <div className="card">
                  <div className="card-title">
                    <span>{session.source_filename}</span>
                    {selectedIds.length > 0 && (
                      <button
                        className="btn btn-sm"
                        onClick={() => setSelectedIds([])}
                      >
                        清空选中
                      </button>
                    )}
                  </div>
                  <div className="muted">
                    实体数: {session.inspection.solid_count} · 总面数:{" "}
                    {session.inspection.total_face_count}
                  </div>
                  <div className="muted">
                    尺寸: {session.inspection.bbox.size_x.toFixed(1)} ×{" "}
                    {session.inspection.bbox.size_y.toFixed(1)} ×{" "}
                    {session.inspection.bbox.size_z.toFixed(1)} mm
                  </div>
                </div>

                <div className="card">
                  <div className="card-title">
                    <span>圆柱孔 ({session.inspection.holes.length})</span>
                  </div>
                  <div className="element-list">
                    {session.inspection.holes.map((hole) => {
                      const isSelected = selectedIds.includes(hole.id);
                      return (
                        <button
                          key={hole.id}
                          className={`element-item ${isSelected ? "selected" : ""}`}
                          onClick={() => toggleSelect(hole.id)}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between" }}>
                            <strong>{hole.id}</strong>
                            <span>Ø{hole.diameter?.toFixed(2)} mm</span>
                          </div>
                          <span className="muted">
                            ({hole.center.map((v) => v.toFixed(1)).join(", ")})
                          </span>
                        </button>
                      );
                    })}
                    {session.inspection.holes.length === 0 && (
                      <div className="muted">未检测到圆柱孔特征</div>
                    )}
                  </div>
                </div>

                <div className="card">
                  <div className="card-title">
                    <span>基准平面 ({session.inspection.planes.length})</span>
                  </div>
                  <div className="element-list">
                    {session.inspection.planes.map((plane) => {
                      const isSelected = selectedIds.includes(plane.id);
                      return (
                        <button
                          key={plane.id}
                          className={`element-item ${isSelected ? "selected" : ""}`}
                          onClick={() => toggleSelect(plane.id)}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between" }}>
                            <strong>{plane.id}</strong>
                            <span>{plane.area.toFixed(0)} mm²</span>
                          </div>
                          <span className="muted">
                            法向 ({plane.normal.map((v) => v.toFixed(2)).join(", ")}) · 中心 (
                            {plane.center.map((v) => v.toFixed(1)).join(", ")})
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </>
            )}
          </div>
        </aside>

        {/* 中央 3D 视口 */}
        <main
          className="viewport-pane"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            const f = e.dataTransfer.files?.[0];
            if (f) handleUploadFile(f);
          }}
        >
          {session ? (
            <Viewport3D
              originalGlbUrl={session.glb_url}
              partGlbUrl={activeVersion?.part_glb_url ?? null}
              partHasInterference={Boolean(activeVersion?.interference.has_interference)}
              inspection={session.inspection}
              selectedIds={selectedIds}
              onToggleSelect={toggleSelect}
            />
          ) : (
            <div className="dropzone">
              <div className="dropzone-box">
                <Box size={40} color="#38bdf8" />
                <strong style={{ fontSize: 16, color: "var(--text)" }}>
                  拖入 .step / .stp / .iges 文件开始建模
                </strong>
                <span className="muted">
                  原模型严格只读。点选基准面与安装孔获取毫米级精确坐标，用自然语言或按住空格说话生成配套结构件与 2D 零件图。
                </span>
                <div style={{ display: "flex", gap: 10, marginTop: 6 }}>
                  <button
                    className="btn btn-primary"
                    disabled={busy}
                    onClick={() => fileInputRef.current?.click()}
                  >
                    <Upload size={14} />
                    选择本地 STEP 文件
                  </button>
                  <button className="btn" disabled={busy} onClick={handleLoadSample}>
                    加载内置 42 步进电机样例
                  </button>
                </div>
              </div>
            </div>
          )}
        </main>

        {/* 右侧栏：意图输入、参数确认、干涉状态与历史版本 */}
        <aside className="sidebar-right">
          <div className="tabs">
            <button
              className={`tab-btn ${rightTab === "design" ? "active" : ""}`}
              onClick={() => setRightTab("design")}
            >
              设计与参数确认
            </button>
            <button
              className={`tab-btn ${rightTab === "history" ? "active" : ""}`}
              onClick={() => setRightTab("history")}
            >
              历史版本 ({versions.length})
            </button>
          </div>

          <div className="scroll-area">
            {error && <div className="error-banner">{error}</div>}

            {rightTab === "design" ? (
              <>
                {session ? (
                  <>
                    <VoiceInput
                      prompt={prompt}
                      onPromptChange={setPrompt}
                      selectedCount={selectedIds.length}
                      llmConfigured={session.llm_configured}
                      asrEnabled={session.asr_enabled}
                      preferMode={preferMode}
                      onPreferModeChange={setPreferMode}
                      loading={busy}
                      onSubmitPlan={handlePlan}
                    />

                    {paramsDraft && planResult && (
                      <ParamForm
                        params={paramsDraft}
                        reasoning={planResult.reasoning}
                        warnings={planResult.warnings}
                        modeUsed={planResult.mode_used}
                        llmConfigured={session.llm_configured}
                        loading={busy}
                        onChange={setParamsDraft}
                        onGenerate={handleGenerate}
                      />
                    )}

                    {activeVersion && (
                      <div className="card">
                        <div className="card-title">
                          <span>3. 干涉检查与导出 ({activeVersion.version_id})</span>
                          <span
                            className={`badge ${
                              activeVersion.interference.has_interference
                                ? "badge-danger"
                                : "badge-ok"
                            }`}
                          >
                            {activeVersion.interference.has_interference ? (
                              <>
                                <ShieldAlert size={12} />
                                检测到干涉
                              </>
                            ) : (
                              <>
                                <CheckCircle2 size={12} />
                                零干涉通过
                              </>
                            )}
                          </span>
                        </div>
                        <div className="muted">{activeVersion.interference.summary}</div>
                        <button
                          className="btn btn-success"
                          disabled={busy}
                          onClick={() => handleExportDrawing("A4")}
                        >
                          <FileDown size={14} />
                          生成 2D 零件图与 3D 导出
                        </button>
                      </div>
                    )}
                  </>
                ) : (
                  <div className="card">
                    <div className="card-title">操作流程</div>
                    <div className="muted">
                      1. 导入 STEP/IGES 模型或加载 42 步进电机样例
                      <br />
                      2. 在 3D 视口点选基准安装面与安装孔
                      <br />
                      3. 语音或文字描述需求 → 核对工程参数 JSON
                      <br />
                      4. 沙箱生成新零件 + OCCT 干涉检查
                      <br />
                      5. 一键导出 STEP / 装配体 / DXF / SVG / PDF
                    </div>
                  </div>
                )}

                {progressLogs.length > 0 && (
                  <div className="card">
                    <div className="card-title">实时运行日志</div>
                    <div className="progress-log">
                      {progressLogs.map((line, idx) => (
                        <div key={idx}>{line}</div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            ) : (
              <HistoryPanel
                versions={versions}
                activeVersionId={activeVersionId}
                loading={busy}
                onRollback={handleRollback}
              />
            )}
          </div>
        </aside>
      </div>

      {drawing && (
        <DrawingModal
          drawing={drawing}
          loading={busy}
          onChangePaperSize={(size) => handleExportDrawing(size)}
          onClose={() => setDrawing(null)}
        />
      )}
    </div>
  );
};
