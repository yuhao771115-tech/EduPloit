import { useEffect, useRef, useState } from "react";
import { DemoApiError, demoRequest } from "./demoApi";

type Scope = "study" | "tutor" | "english" | "custom" | "presentation" | "presentation_revision" | "image" | "video" | "knowledge_graph";

export function PromptInput({ label, placeholder, rows, maxLength, value, disabled, scope, context = "", onChange, onSessionExpired }: {
  label: string;
  placeholder: string;
  rows: number;
  maxLength: number;
  value: string;
  disabled?: boolean;
  scope: Scope;
  context?: string;
  onChange: (value: string) => void;
  onSessionExpired: () => void;
}) {
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [undo, setUndo] = useState<{ original: string; refined: string } | null>(null);
  const request = useRef<AbortController | null>(null);
  const current = useRef({ value, scope, context, disabled });
  current.current = { value, scope, context, disabled };

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (request.current) {
      request.current.abort();
      request.current = null;
      setWorking(false);
    }
  }, [value, scope, context, disabled]);

  async function refine() {
    if (request.current || disabled || !value.trim()) return;
    const controller = new AbortController();
    request.current = controller;
    setWorking(true);
    setError("");
    setNotice("");
    try {
      const result = await demoRequest<{ text: string }>("/prompt-refinement", "POST", { scope, text: value, context }, controller.signal);
      if (controller.signal.aborted || current.current.disabled || current.current.value !== value
        || current.current.scope !== scope || current.current.context !== context) return;
      if (result.text.length > maxLength) {
        setError("润色结果过长，原文已保留。");
        return;
      }
      if (result.text !== value) {
        setUndo({ original: value, refined: result.text });
        onChange(result.text);
      } else {
        setNotice("这段描述已经清楚，可以直接提交。");
      }
    } catch (failure) {
      if (controller.signal.aborted) return;
      if (failure instanceof DemoApiError && failure.status === 401) onSessionExpired();
      else setError(failure instanceof DemoApiError ? failure.message : "润色失败，原文已保留。");
    } finally {
      if (request.current === controller) {
        request.current = null;
        setWorking(false);
      }
    }
  }

  return (
    <div className="prompt-entry">
      <div className="prompt-field">
        <textarea aria-label={label} placeholder={placeholder} rows={rows} maxLength={maxLength} value={value} disabled={disabled}
          onChange={(event) => {
            request.current?.abort();
            request.current = null;
            setWorking(false);
            setUndo(null);
            setError("");
            setNotice("");
            onChange(event.target.value);
          }} />
        <div className="prompt-field-actions">
          {undo && value === undo.refined && <button className="text-button" type="button" disabled={disabled || working}
            onClick={() => { onChange(undo.original); setUndo(null); }}>撤销</button>}
          <button className="prompt-refine" type="button" disabled={disabled || working || !value.trim()}
            onClick={() => void refine()} aria-label="润色提示词" aria-busy={working}>
            {working ? "润色中…" : "✦ 润色"}
          </button>
        </div>
      </div>
      {error && <p className="prompt-feedback" role="alert">{error}</p>}
      {notice && <p className="prompt-notice" role="status">{notice}</p>}
    </div>
  );
}
