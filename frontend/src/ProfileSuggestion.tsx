import { useEffect, useState } from "react";
import { DemoApiError, demoRequest } from "./demoApi";

export type Suggestion = {
  id: string;
  field: string;
  before: string;
  after: string;
  quote: string;
  status: "pending" | "accepted" | "dismissed";
};

export function ProfileSuggestion({ suggestion, onSessionExpired, onAccepted }: {
  suggestion: Suggestion;
  onSessionExpired: () => void;
  onAccepted?: () => void;
}) {
  const [status, setStatus] = useState(suggestion.status);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => setStatus(suggestion.status), [suggestion.status]);

  async function resolve(action: "accept" | "dismiss") {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await demoRequest<Suggestion>(`/profile-suggestions/${suggestion.id}`, "POST", { action });
      setStatus(result.status);
      if (action === "accept" && result.status === "accepted") onAccepted?.();
    } catch (reason) {
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError(reason instanceof Error ? reason.message : "暂时无法保存，请重试。");
    } finally {
      setBusy(false);
    }
  }

  return <section className="profile-suggestion" aria-label="画像更新建议">
    <h3>{suggestion.field}</h3>
    <p>{suggestion.before} → {suggestion.after}</p>
    <blockquote>{suggestion.quote}</blockquote>
    {status === "pending" ? <div className="profile-suggestion-actions">
      <button type="button" className="secondary" disabled={busy} onClick={() => void resolve("accept")}>更新画像</button>
      <button type="button" className="text-button" disabled={busy} onClick={() => void resolve("dismiss")}>暂不更新</button>
    </div> : <p role="status">{status === "accepted" ? "已更新画像" : "已略过建议"}</p>}
    {error && <p className="error" role="alert">{error}</p>}
  </section>;
}
