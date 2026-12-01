import { useRef, useState } from "react";
import { DemoApiError, demoRequest } from "./demoApi";

export function HistoryDeleteButton({ title, onDelete, disabled, confirmation, label = "删除" }: {
  title: string;
  onDelete: () => void;
  disabled?: boolean;
  confirmation?: string;
  label?: string;
}) {
  const name = title.length > 70 ? title.slice(0, 69) + "…" : title;
  return <button type="button" className="history-delete" disabled={disabled}
    aria-label={`${label}：${name}`}
    onClick={() => {
      if (window.confirm(confirmation ?? `删除「${name}」的历史记录？`)) onDelete();
    }}>{label}</button>;
}

export function useHistoryDeletion(onSessionExpired: () => void) {
  const pending = useRef(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");

  async function remove(path: string, onDeleted: () => void) {
    if (pending.current) return;
    pending.current = true;
    setDeleting(true);
    setError("");
    try {
      await demoRequest<void>(path, "DELETE");
      onDeleted();
    } catch (failure) {
      if (failure instanceof DemoApiError && failure.status === 401) onSessionExpired();
      else setError(failure instanceof DemoApiError ? failure.message : "删除失败，请重试。");
    } finally {
      pending.current = false;
      setDeleting(false);
    }
  }

  return { deleting, error, remove };
}
