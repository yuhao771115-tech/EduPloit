import { useEffect, useState } from "react";
import { DemoApiError, demoRequest } from "./demoApi";

type Item = { id: string; prompt: string; options: string[]; selected: number | null; correct: number | null; explanation: string | null };

export function PracticePanel({ onSessionExpired }: { onSessionExpired: () => void }) {
  const [items, setItems] = useState<Item[]>([]);
  const [selected, setSelected] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void demoRequest<Item[]>("/practice/items", "GET", undefined, controller.signal).then(setItems).catch((reason) => {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError("无法读取小测，请重新打开后重试。");
    });
    return () => controller.abort();
  }, [onSessionExpired]);

  async function submit(item: Item) {
    if (busy || selected[item.id] === undefined) return;
    setBusy(item.id);
    setError("");
    try {
      const result = await demoRequest<Item>(`/practice/items/${item.id}/answer`, "POST", { option: selected[item.id] });
      setItems((current) => current.map((entry) => entry.id === result.id ? result : entry));
    } catch (reason) {
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError(reason instanceof Error ? reason.message : "提交失败，请重试。");
    } finally {
      setBusy("");
    }
  }

  return (
    <section className="practice-panel" aria-labelledby="practice-heading">
      <h2 id="practice-heading">数据结构基础小测</h2>
      <p className="profile-muted">首次作答计入「概念理解」。完成至少 3 道题、覆盖 2 个知识点后可在个人信息查看分数。</p>
      {error && <p className="error" role="alert">{error}</p>}
      {!items.length && !error && <p role="status" className="profile-muted">正在读取题目…</p>}
      {items.map((item, index) => (
        <article className="card practice-item" key={item.id}>
          <h3>{index + 1}. {item.prompt}</h3>
          <div className="answer-options" role="group" aria-label={item.prompt}>
            {item.options.map((label, option) => (
              <button key={label} type="button" className="answer-option" disabled={item.selected !== null || !!busy}
                aria-pressed={(item.selected ?? selected[item.id]) === option}
                onClick={() => setSelected({ ...selected, [item.id]: option })}>{label}</button>
            ))}
          </div>
          {item.selected === null ? (
            <button type="button" className="secondary" disabled={!!busy || selected[item.id] === undefined}
              onClick={() => void submit(item)}>{busy === item.id ? "提交中…" : "提交答案"}</button>
          ) : <p className="profile-muted">{item.selected === item.correct ? "答对了。" : "正确答案为「" + item.options[item.correct!] + "」。"}{item.explanation}</p>}
        </article>
      ))}
    </section>
  );
}
