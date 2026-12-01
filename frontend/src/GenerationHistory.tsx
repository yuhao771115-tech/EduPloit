import { useEffect, useId, useRef, useState } from "react";
import { HistoryDeleteButton } from "./HistoryDelete";

type HistoryRecord = { id: string; title: string; status: string; active: boolean };

export function GenerationHistory({ label = "生成记录", records, currentId, loading, error, deleteError,
  disableDelete, onSelect, onDelete }: {
  label?: string;
  records: HistoryRecord[];
  currentId: string | undefined;
  loading: boolean;
  error: string;
  deleteError: string;
  disableDelete: boolean;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
}) {
  const panelId = useId();
  const [open, setOpen] = useState(false);
  const control = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  function close() {
    setOpen(false);
    button.current?.focus();
  }

  useEffect(() => {
    if (!open) return;
    function closeOutside(event: PointerEvent) {
      if (event.target instanceof Node && !control.current?.contains(event.target)) setOpen(false);
    }
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") close();
    }
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [open]);

  return (
    <div className="generation-history" ref={control}>
      <button type="button" className="secondary generation-history-button" ref={button}
        aria-expanded={open} aria-controls={panelId} onClick={() => setOpen((visible) => !visible)}>
        {label}<span className="generation-history-caret" aria-hidden="true" />
      </button>
      <section className="card generation-history-popover" id={panelId} aria-label={label} hidden={!open}>
        {error && <p className="prompt-feedback" role="status">{error}</p>}
        {deleteError && <p className="error" role="alert">{deleteError}</p>}
        {!error && !records.length && <p className="profile-muted">{loading ? "正在读取…" : "暂无生成记录。"}</p>}
        {records.length > 0 && <ul className="generation-history-list">
          {records.map((record) => <li className="history-row" key={record.id}>
            <button className="history-entry" type="button" aria-current={record.id === currentId ? "true" : undefined}
              title={record.title} onClick={() => { onSelect(record.id); close(); }}>
              <span>{record.title}</span><small>{record.status}</small>
            </button>
            <HistoryDeleteButton title={record.title} disabled={disableDelete}
              confirmation={record.active ? "从历史记录移除这条任务？后台生成会继续。" : undefined}
              onDelete={() => onDelete(record.id)} />
          </li>)}
        </ul>}
      </section>
    </div>
  );
}
