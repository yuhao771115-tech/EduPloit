import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { Ref } from "react";
import { DemoApiError, demoRequest } from "./demoApi";
import { daysUntil, formatPlanDate, localDate, planApi } from "./planChecklist";

type StudyPlan = {
  today: string;
  detail_status: "empty" | "ready" | "unavailable";
  items: {
    id: string;
    title: string;
    due_on: string;
    start_on: string;
    steps: string[];
  }[];
};

type SavedStudyPlan = { plan: StudyPlan | null; tasks_changed: boolean };
const studyPlanApi = `${planApi}/study-plan`;

export function useChecklistStudyPlan(revision: number, onSessionExpired: () => void) {
  const active = useRef<AbortController | null>(null);
  const [saved, setSaved] = useState<SavedStudyPlan | null>(null);
  const [generating, setGenerating] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [generationError, setGenerationError] = useState("");
  const [reload, setReload] = useState(0);
  const expireSession = useEffectEvent(() => onSessionExpired());

  useEffect(() => () => active.current?.abort(), []);

  useEffect(() => {
    if (generating) return;
    let pending: AbortController | undefined;
    function load() {
      pending?.abort();
      const request = new AbortController();
      pending = request;
      void demoRequest<SavedStudyPlan>(studyPlanApi, "GET", undefined, request.signal)
        .then((data) => {
          if (request.signal.aborted) return;
          setSaved(data);
          setLoadError(false);
        })
        .catch((reason) => {
          if (request.signal.aborted) return;
          if (reason instanceof DemoApiError && reason.status === 401) expireSession();
          else setLoadError(true);
        });
    }
    load();
    window.addEventListener("focus", load);
    return () => {
      pending?.abort();
      window.removeEventListener("focus", load);
    };
  }, [revision, generating, reload]);

  async function generate() {
    if (active.current) return;
    const request = new AbortController();
    active.current = request;
    setGenerating(true);
    setGenerationError("");
    try {
      const plan = await demoRequest<StudyPlan>(studyPlanApi, "POST", { today: localDate() }, request.signal);
      if (!request.signal.aborted) {
        setSaved({ plan, tasks_changed: false });
        setLoadError(false);
      }
    } catch (reason) {
      if (request.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setGenerationError(reason instanceof DemoApiError ? reason.message : "无法生成学习计划，请重试。");
    } finally {
      active.current = null;
      if (!request.signal.aborted) setGenerating(false);
    }
  }

  function retryLoad() {
    setLoadError(false);
    setReload((version) => version + 1);
  }

  return { saved, generating, loadError, generationError, generate, retryLoad };
}

function deadline(days: number) {
  if (days < 0) return { tone: "overdue", label: `已逾期 ${Math.abs(days)} 天` };
  if (days === 0) return { tone: "urgent", label: "今天到期" };
  if (days === 1) return { tone: "urgent", label: "明天到期" };
  return { tone: days <= 7 ? "near" : "later", label: `剩余 ${days} 天` };
}

function scheduleDate(date: string, today: string) {
  return formatPlanDate(date, date.slice(0, 4) !== today.slice(0, 4));
}

export function ChecklistStudyPlan({ noteRef, state, today, disabled, navigationError, onGenerate, onOpenTask }: {
  noteRef: Ref<HTMLElement>;
  state: ReturnType<typeof useChecklistStudyPlan>;
  today: string;
  disabled: boolean;
  navigationError: string;
  onGenerate: () => void;
  onOpenTask: (id: string) => void;
}) {
  const { saved, generating, loadError, generationError, retryLoad } = state;
  const plan = saved?.plan;
  const startingToday = plan?.items.filter((item) => item.start_on === today).length ?? 0;
  const detailedItems = plan?.items.filter((item) => item.steps.length).length ?? 0;
  const outdated = Boolean(plan && (saved?.tasks_changed || today !== plan.today));

  return (
    <section id="checklist-study-note" className="card checklist-study-note" ref={noteRef} tabIndex={-1} aria-labelledby="checklist-study-title">
      <header className="checklist-study-header">
        <h2 id="checklist-study-title">学习计划</h2>
        {plan && <span>{scheduleDate(plan.today, today)}生成</span>}
      </header>
      {navigationError && <p className="checklist-study-status" role="alert">{navigationError}</p>}
      <div className="checklist-study-content" tabIndex={0} role="region" aria-label="学习计划内容" key={plan?.today}>
        {generating && <p className="checklist-study-status" role="status">正在根据任务清单生成学习计划…</p>}
        {!generating && !saved && !loadError && <p className="checklist-study-status" role="status">正在读取学习计划…</p>}
        {!generating && loadError && <p className="checklist-study-status" role="alert">
          无法读取已保存的学习计划。 <button className="text-button" type="button" onClick={retryLoad}>重试读取</button>
        </p>}
        {generationError && <p className="checklist-study-status" role="alert">
          {generationError} <button className="text-button" type="button" disabled={disabled} onClick={onGenerate}>重新生成</button>
        </p>}
        {!generating && !generationError && saved && !plan && <p className="checklist-study-status">
          点击「生成学习计划」，便签会按优先顺序列出建议。
        </p>}
        {outdated && !generating && <p className="checklist-study-status">
          {saved?.tasks_changed ? "任务清单已变更。" : "这张便签按生成当天的情况安排。"}{" "}
          <button className="text-button" type="button" disabled={disabled} onClick={onGenerate}>更新计划</button>
        </p>}
        {plan?.detail_status === "empty" && <p className="checklist-study-status">生成时暂无待完成任务。</p>}
        {plan && plan.items.length > 0 && <>
          <p className="checklist-study-summary" role="status">
            <strong>{plan.items.length} 项安排</strong>
            {!outdated && startingToday > 0 && <span>建议今天开始 {startingToday} 项</span>}
          </p>
          {plan.detail_status === "unavailable" && <p className="checklist-study-status">
            已按截止日期排序。智能体暂时无法细化步骤。{" "}
            {!outdated && !generating && <button className="text-button" type="button" disabled={disabled} onClick={onGenerate}>重试生成</button>}
          </p>}
          {detailedItems > 0 && detailedItems < plan.items.length &&
            <p className="checklist-study-status">已细化最紧迫的 {detailedItems} 项任务。</p>}
          <ol className="checklist-study-tasks" aria-label="按优先顺序排列的学习计划">
            {plan.items.map((item, index) => {
              const timing = deadline(daysUntil(item.due_on, today));
              const due = scheduleDate(item.due_on, today);
              const start = scheduleDate(item.start_on, today);
              return <li className="checklist-study-item" key={item.id}>
                <div className="checklist-study-item-header">
                  <h3>
                    <button type="button" className="text-button checklist-study-task-link" disabled={disabled}
                      aria-label={`在日历中查看 ${item.title}`} onClick={() => onOpenTask(item.id)}>
                      {item.title}
                    </button>
                  </h3>
                  <span className="checklist-study-deadline" data-tone={timing.tone}>{timing.label}</span>
                </div>
                <p className="checklist-study-dates">{due}截止 · {item.start_on === today ? "建议今天开始" : `建议 ${start} 开始`}</p>
                {item.steps.length > 0 && <details className="checklist-study-details" open={index === 0}>
                  <summary>学习步骤</summary>
                  <ol className="checklist-study-steps">
                    {item.steps.map((step, stepIndex) => <li key={stepIndex}>{step}</li>)}
                  </ol>
                </details>}
              </li>;
            })}
          </ol>
        </>}
      </div>
    </section>
  );
}
