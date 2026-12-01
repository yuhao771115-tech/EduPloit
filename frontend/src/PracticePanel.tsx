import { useEffect, useState } from "react";
import { DemoApiError, demoRequest } from "./demoApi";

type Item = {
  id: string; prompt: string; options: string[]; selected: number | null; correct: number | null;
  explanation: string | null; score: number | null; maximum: number | null;
};

const axes = {
  concept_understanding: { label: "概念理解", description: "首次作答计入概念理解，至少 3 题并覆盖 2 个知识点后显示分数。" },
  problem_solving: { label: "解题思路", description: "选择包含必要条件、适用方法和完整步骤的思路。首次作答计入评估。" },
  transfer: { label: "迁移能力", description: "为新约束选择并调整方法，首次作答计入评估。" },
  retention: { label: "复习保持", description: "在首次通过知识点后的 48 小时至 14 天内完成独立复查。" },
} as const;

export function PracticePanel({ onSessionExpired }: { onSessionExpired: () => void }) {
  const [items, setItems] = useState<Item[]>([]);
  const [selected, setSelected] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [axis, setAxis] = useState<keyof typeof axes>("concept_understanding");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    void demoRequest<Item[]>(`/practice/items?axis=${axis}`, "GET", undefined, controller.signal).then((result) => {
      if (!controller.signal.aborted) setItems(result);
    }).catch((reason) => {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError("无法读取小测，请重新打开后重试。");
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [axis, onSessionExpired]);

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
      <h2 id="practice-heading">数据结构小测</h2>
      <div className="practice-axis-picker" role="group" aria-label="小测评估维度">
        {Object.entries(axes).map(([key, entry]) => <button className="secondary" type="button" key={key} disabled={!!busy}
          aria-pressed={axis === key} onClick={() => {
            if (axis === key) return;
            setLoading(true); setItems([]); setError(""); setAxis(key as keyof typeof axes);
          }}>{entry.label}</button>)}
      </div>
      <p className="profile-muted">{axes[axis].description}</p>
      {error && <p className="error" role="alert">{error}</p>}
      {!items.length && !error && <p role="status" className="profile-muted">{loading ? "正在读取题目…" : "当前没有开放的复查题。"}</p>}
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
          ) : <p className="profile-muted">
            {item.score !== null && item.maximum !== null && `得分 ${item.score}/${item.maximum}。 `}
            {item.selected === item.correct ? "答对了。" : "参考答案为「" + item.options[item.correct!] + "」。"}{item.explanation}
          </p>}
        </article>
      ))}
    </section>
  );
}
