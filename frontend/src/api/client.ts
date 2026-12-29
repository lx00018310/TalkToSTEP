import type {
  DrawingExportResponse,
  EngineeringParams,
  HistoryResponse,
  PlanResponse,
  SessionCreateResponse,
  VersionRecord,
  WsProgressEvent,
} from "../types/cad";

async function handleResponse<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    let detail = `请求失败 (${resp.status})`;
    try {
      const data = await resp.json();
      if (typeof data.detail === "string") {
        detail = data.detail;
      } else if (data.detail) {
        detail = JSON.stringify(data.detail);
      }
    } catch {
      const text = await resp.text();
      if (text) detail = text;
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export async function uploadStepFile(file: File): Promise<SessionCreateResponse> {
  const form = new FormData();
  form.append("file", file);
  const resp = await fetch("/api/sessions/upload", {
    method: "POST",
    body: form,
  });
  return handleResponse<SessionCreateResponse>(resp);
}

export async function loadSampleSession(sampleName = "nema17_motor"): Promise<SessionCreateResponse> {
  const resp = await fetch(`/api/sessions/sample?name=${encodeURIComponent(sampleName)}`, {
    method: "POST",
  });
  return handleResponse<SessionCreateResponse>(resp);
}

export async function planEngineeringParams(
  sessionId: string,
  prompt: string,
  selectedElementIds: string[],
  preferMode: "auto" | "llm" | "parametric_template" = "auto",
): Promise<PlanResponse> {
  const resp = await fetch(`/api/sessions/${sessionId}/plan`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      prompt,
      selected_element_ids: selectedElementIds,
      prefer_mode: preferMode,
    }),
  });
  return handleResponse<PlanResponse>(resp);
}

export async function generateCompanionPart(
  sessionId: string,
  payload: {
    prompt: string;
    selected_element_ids: string[];
    params: EngineeringParams;
    custom_code?: string | null;
  },
): Promise<VersionRecord> {
  const resp = await fetch(`/api/sessions/${sessionId}/generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleResponse<VersionRecord>(resp);
}

export async function fetchHistory(sessionId: string): Promise<HistoryResponse> {
  const resp = await fetch(`/api/sessions/${sessionId}/versions`);
  return handleResponse<HistoryResponse>(resp);
}

export async function rollbackVersion(
  sessionId: string,
  versionId: string,
): Promise<VersionRecord> {
  const resp = await fetch(`/api/sessions/${sessionId}/versions/${versionId}/rollback`, {
    method: "POST",
  });
  return handleResponse<VersionRecord>(resp);
}

export async function exportDrawing(
  sessionId: string,
  versionId: string,
  paperSize: "A4" | "A3" = "A4",
  title?: string,
): Promise<DrawingExportResponse> {
  const resp = await fetch(`/api/sessions/${sessionId}/versions/${versionId}/drawing`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ paper_size: paperSize, title }),
  });
  return handleResponse<DrawingExportResponse>(resp);
}

export async function transcribeAudioFile(audioBlob: Blob): Promise<{ text: string; engine: string }> {
  const form = new FormData();
  form.append("file", audioBlob, "recording.webm");
  const resp = await fetch("/api/asr/transcribe", {
    method: "POST",
    body: form,
  });
  return handleResponse<{ text: string; engine: string }>(resp);
}

export function connectProgressSocket(
  sessionId: string,
  onEvent: (event: WsProgressEvent) => void,
): WebSocket {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${window.location.host}/ws/sessions/${sessionId}`);
  ws.onmessage = (evt) => {
    try {
      const parsed = JSON.parse(evt.data) as WsProgressEvent;
      onEvent(parsed);
    } catch {
      // 忽略无法解析的心跳文本
    }
  };
  return ws;
}
