import React, { useEffect, useRef, useState } from "react";
import { Mic, MicOff, Sparkles, Upload } from "lucide-react";
import { transcribeAudioFile } from "../api/client";

interface VoiceInputProps {
  prompt: string;
  onPromptChange: (value: string) => void;
  selectedCount: number;
  llmConfigured: boolean;
  asrEnabled: boolean;
  preferMode: "auto" | "llm" | "parametric_template";
  onPreferModeChange: (mode: "auto" | "llm" | "parametric_template") => void;
  loading: boolean;
  onSubmitPlan: () => void;
}

const EXAMPLE_PROMPTS = [
  "基于选中的安装面和4个孔，做一个8mm厚的L型安装支架，底板往-X延伸60mm，底板打2个M6腰型孔，拐角加5mm加强筋。",
  "基于选中的安装面和4个孔，做一个10mm厚的过渡转接板，孔径留0.4mm间隙。",
  "基于选中的安装面，做一个8mm厚的法兰固定套板，倒角2mm。",
];

type SpeechRecognitionCtor = new () => {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((ev: any) => void) | null;
  onerror: ((ev: any) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};

function getBrowserSpeechRecognition(): SpeechRecognitionCtor | null {
  const w = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export const VoiceInput: React.FC<VoiceInputProps> = ({
  prompt,
  onPromptChange,
  selectedCount,
  llmConfigured,
  asrEnabled,
  preferMode,
  onPreferModeChange,
  loading,
  onSubmitPlan,
}) => {
  const [listening, setListening] = useState(false);
  const [voiceMessage, setVoiceMessage] = useState<string | null>(null);
  const recognitionRef = useRef<InstanceType<SpeechRecognitionCtor> | null>(null);
  const spaceHoldingRef = useRef(false);
  const audioInputRef = useRef<HTMLInputElement | null>(null);
  const speechSupported = Boolean(getBrowserSpeechRecognition());

  const startVoice = () => {
    const Ctor = getBrowserSpeechRecognition();
    if (!Ctor) {
      setVoiceMessage("当前浏览器不支持 Web Speech API，请直接输入文字或上传音频。");
      return;
    }
    if (recognitionRef.current) return;
    try {
      const rec = new Ctor();
      rec.lang = "zh-CN";
      rec.interimResults = true;
      rec.continuous = true;
      let finalTranscript = prompt ? `${prompt} ` : "";
      rec.onresult = (ev: any) => {
        let interim = "";
        for (let i = ev.resultIndex; i < ev.results.length; i += 1) {
          const text = ev.results[i][0]?.transcript ?? "";
          if (ev.results[i].isFinal) {
            finalTranscript += text;
          } else {
            interim += text;
          }
        }
        onPromptChange((finalTranscript + interim).trim());
      };
      rec.onerror = (ev: any) => {
        setVoiceMessage(`语音识别错误: ${ev.error ?? "unknown"}`);
        setListening(false);
        recognitionRef.current = null;
      };
      rec.onend = () => {
        setListening(false);
        recognitionRef.current = null;
      };
      recognitionRef.current = rec;
      rec.start();
      setListening(true);
      setVoiceMessage("正在聆听中文语音指令...");
    } catch (err) {
      setVoiceMessage(err instanceof Error ? err.message : "无法启动麦克风");
      setListening(false);
      recognitionRef.current = null;
    }
  };

  const stopVoice = () => {
    if (recognitionRef.current) {
      recognitionRef.current.stop();
      recognitionRef.current = null;
    }
    setListening(false);
    setVoiceMessage(null);
  };

  // 支持在非输入框焦点时“按住空格说话，松开结束”
  useEffect(() => {
    if (!speechSupported) return;
    const isEditable = (target: EventTarget | null) => {
      if (!(target instanceof HTMLElement)) return false;
      const tag = target.tagName;
      return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.code === "Space" && !e.repeat && !isEditable(e.target)) {
        e.preventDefault();
        spaceHoldingRef.current = true;
        startVoice();
      }
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.code === "Space" && spaceHoldingRef.current) {
        e.preventDefault();
        spaceHoldingRef.current = false;
        stopVoice();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [speechSupported, prompt]);

  const handleAudioFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setVoiceMessage("正在调用后端离线 ASR 转写...");
    try {
      const res = await transcribeAudioFile(file);
      onPromptChange(res.text);
      setVoiceMessage(`转写完成 (${res.engine})`);
    } catch (err) {
      setVoiceMessage(err instanceof Error ? err.message : "音频转写失败");
    }
  };

  return (
    <div className="card">
      <div className="card-title">
        <span>1. 语音 / 文字描述意图</span>
        <span className={`badge ${selectedCount > 0 ? "badge-ok" : "badge-warn"}`}>
          已选 {selectedCount} 个特征
        </span>
      </div>

      <textarea
        className="textarea"
        placeholder="示例：基于选中的安装面和4个孔，做一个8mm厚的L型安装支架，底板往-X延伸60mm，打2个M6腰型孔，拐角加5mm加强筋。"
        value={prompt}
        onChange={(e) => onPromptChange(e.target.value)}
      />

      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        {EXAMPLE_PROMPTS.map((sample, idx) => (
          <button
            key={idx}
            type="button"
            className="btn btn-sm"
            onClick={() => onPromptChange(sample)}
          >
            示例 {idx + 1}
          </button>
        ))}
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <button
          type="button"
          className={`btn btn-sm ${listening ? "btn-danger" : ""}`}
          onClick={() => (listening ? stopVoice() : startVoice())}
          title="点击切换语音，或在视口区域按住空格键说话"
        >
          {listening ? <MicOff size={14} /> : <Mic size={14} />}
          {listening ? "停止语音" : "语音输入 (按住空格)"}
        </button>

        {asrEnabled && (
          <>
            <input
              ref={audioInputRef}
              type="file"
              accept="audio/*"
              hidden
              onChange={handleAudioFileUpload}
            />
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => audioInputRef.current?.click()}
            >
              <Upload size={14} />
              离线音频转写
            </button>
          </>
        )}

        <select
          className="select"
          style={{ width: "auto", flex: 1, minWidth: 120 }}
          value={preferMode}
          onChange={(e) =>
            onPreferModeChange(e.target.value as "auto" | "llm" | "parametric_template")
          }
        >
          <option value="auto">
            自动模式 ({llmConfigured ? "优先 LLM" : "本地参数化模板"})
          </option>
          <option value="llm" disabled={!llmConfigured}>
            LLM 大模型模式 {llmConfigured ? "" : "(未配置 Key)"}
          </option>
          <option value="parametric_template">确定性参数化模板</option>
        </select>
      </div>

      {voiceMessage && <div className="muted">{voiceMessage}</div>}

      <button
        type="button"
        className="btn btn-primary"
        disabled={loading || !prompt.trim()}
        onClick={onSubmitPlan}
      >
        <Sparkles size={14} />
        {loading ? "正在解析工程参数..." : "解析工程参数 JSON"}
      </button>
    </div>
  );
};
