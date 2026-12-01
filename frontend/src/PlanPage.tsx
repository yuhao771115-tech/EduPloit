import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useSearchParams } from "react-router";
import { ChecklistStudyPlan, useChecklistStudyPlan } from "./ChecklistStudyPlan";
import { DemoApiError, demoRequest } from "./demoApi";
import { WorkspaceHeader } from "./WorkspaceHeader";
import { calendarDate, dateKey, formatPlanDate, localDate, planApi, validDate } from "./planChecklist";
import type { PlanTask } from "./planChecklist";

const weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
const noTasks: PlanTask[] = [];

function monthGrid(month: string) {
  const first = calendarDate(`${month}-01`);
  const offset = (first.getUTCDay() + 6) % 7;
  return Array.from({ length: 42 }, (_, index) => {
    const date = new Date(first);
    date.setUTCDate(1 + index - offset);
    return dateKey(date);
  });
}

function adjacentMonth(month: string, delta: number) {
  const date = calendarDate(`${month}-01`);
  date.setUTCMonth(date.getUTCMonth() + delta);
  return dateKey(date);
}

export function PlanPage({ onSessionExpired, onTasksChanged, taskRevision }: {
  onSessionExpired: () => void;
  onTasksChanged: () => void;
  taskRevision: number;
}) {
  const [params, setParams] = useSearchParams();
  const [today, setToday] = useState(localDate);
  const [result, setResult] = useState<{ range: string; tasks: PlanTask[]; error?: string } | null>(null);
  const [reload, setReload] = useState(0);
  const [working, setWorking] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [taskNavigationError, setTaskNavigationError] = useState("");
  const note = useRef<HTMLElement>(null);
  const taskLookup = useRef<AbortController | null>(null);
  const studyPlan = useChecklistStudyPlan(taskRevision, onSessionExpired);
  const expireSession = useEffectEvent(() => onSessionExpired());
  const requestedDay = params.get("date");
  const selected = validDate(requestedDay) ? requestedDay : today;
  const selectedTaskId = params.get("task");
  const month = selected.slice(0, 7);
  const days = monthGrid(month);
  const calendarDays = days.filter((day) => day !== null);
  const start = calendarDays[0];
  const end = calendarDays.at(-1);
  const range = `start=${start}&end=${end}`;
  const current = result?.range === range ? result : null;
  const previous = adjacentMonth(month, -1);
  const next = adjacentMonth(month, 1);

  useEffect(() => () => taskLookup.current?.abort(), []);

  useEffect(() => {
    const update = () => setToday(localDate());
    const timer = window.setInterval(update, 60_000);
    window.addEventListener("focus", update);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", update);
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void demoRequest<PlanTask[]>(`${planApi}?${range}`, "GET", undefined, controller.signal)
      .then((tasks) => { if (!controller.signal.aborted) setResult({ range, tasks }); })
      .catch((reason) => {
        if (controller.signal.aborted) return;
        if (reason instanceof DemoApiError && reason.status === 401) expireSession();
        else setResult({ range, tasks: [], error: "无法读取计划，请重试。" });
      });
    return () => controller.abort();
  }, [range, reload]);

  const tasksByDay = new Map<string, PlanTask[]>();
  for (const task of current?.tasks ?? []) {
    const dayTasks = tasksByDay.get(task.due_on);
    if (dayTasks) dayTasks.push(task);
    else tasksByDay.set(task.due_on, [task]);
  }
  const selectedTasks = tasksByDay.get(selected) ?? noTasks;

  function selectDate(date: string) {
    taskLookup.current?.abort();
    if (date === selected && !selectedTaskId) return;
    setError("");
    setMessage("");
    setParams({ date });
  }

  function reloadCalendar() {
    setResult(null);
    setReload((version) => version + 1);
  }

  function generateStudyPlan() {
    setTaskNavigationError("");
    note.current?.focus({ preventScroll: true });
    note.current?.scrollIntoView({ block: "nearest" });
    void studyPlan.generate();
  }

  async function openStudyTask(id: string) {
    taskLookup.current?.abort();
    const request = new AbortController();
    taskLookup.current = request;
    setTaskNavigationError("");
    try {
      const task = await demoRequest<PlanTask>(`${planApi}/${id}`, "GET", undefined, request.signal);
      if (request.signal.aborted) return;
      setError("");
      setMessage("");
      if (selected !== task.due_on || selectedTaskId !== task.id) setParams({ date: task.due_on, task: task.id });
      reloadCalendar();
    } catch (reason) {
      if (request.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setTaskNavigationError(reason instanceof DemoApiError && reason.status === 404
        ? "这项任务已删除，可重新生成学习计划。"
        : "暂时无法打开这项任务，请重试。");
    }
  }

  async function changeTask(method: string, id?: string, data?: object) {
    if (working) return false;
    setWorking(true);
    setError("");
    setMessage("");
    try {
      const task = await demoRequest<PlanTask | undefined>(`${planApi}${id ? `/${id}` : ""}`, method, data);
      setResult((current) => {
        if (!current || current.range !== range) return current;
        if (!task) return { range, tasks: current.tasks.filter((item) => item.id !== id) };
        if (id) return { range, tasks: current.tasks.map((item) => item.id === id ? task : item) };
        return { range, tasks: [...current.tasks, task] };
      });
      if (task && task.due_on !== selected) setMessage(`计划已保存至 ${formatPlanDate(task.due_on)}。`);
      onTasksChanged();
      return true;
    } catch (reason) {
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError(reason instanceof DemoApiError ? reason.message : "无法保存计划，请重试。");
      return false;
    } finally {
      setWorking(false);
    }
  }

  return (
    <main className="workspace plan-workspace">
      <WorkspaceHeader title="计划清单" tone="study" size="compact"
        description="在日历上安排每天的学习任务，临近时在站内收到提醒。"
        actions={<button className="primary" type="button" aria-controls="checklist-study-note"
          disabled={working || studyPlan.generating} onClick={generateStudyPlan}>
          {studyPlan.generating ? "正在生成…" : studyPlan.saved?.plan ? "重新生成学习计划" : "生成学习计划"}
        </button>} />
      <div className="plan-layout">
        <section className="card plan-calendar" aria-labelledby="plan-calendar-title">
          <header className="plan-calendar-header">
            <h2 id="plan-calendar-title" aria-live="polite">{Number(month.slice(0, 4))} 年 {Number(month.slice(5))} 月</h2>
            <div className="plan-calendar-controls">
              <button className="secondary plan-icon-button" type="button" aria-label="上个月" disabled={!previous || working}
                onClick={() => previous && selectDate(previous)}>‹</button>
              <button className="secondary plan-today-button" type="button" disabled={working} onClick={() => selectDate(today)}>今天</button>
              <button className="secondary plan-icon-button" type="button" aria-label="下个月" disabled={!next || working}
                onClick={() => next && selectDate(next)}>›</button>
            </div>
          </header>
          <div className="plan-weekdays" aria-hidden="true">{weekdays.map((day) => <span key={day}>{day}</span>)}</div>
          <div className="plan-grid" aria-busy={!current}>
            {days.map((day, index) => {
              if (!day) return <div key={index} className="plan-day plan-day-blank" aria-hidden="true" />;
              const tasks = tasksByDay.get(day) ?? noTasks;
              const pending = tasks.filter((task) => !task.completed).length;
              return (
                <button key={day} type="button" className="plan-day" data-outside={!day.startsWith(month)}
                  aria-pressed={day === selected} aria-current={day === today ? "date" : undefined}
                  aria-label={`${formatPlanDate(day, true)}${tasks.length ? `，${pending} 项待完成，${tasks.length - pending} 项已完成` : ""}`}
                  disabled={working} onClick={() => selectDate(day)}>
                  <span className="plan-day-number">{Number(day.slice(8))}</span>
                  {tasks.length > 0 && <span className="plan-day-mobile-count" data-completed={!pending} aria-hidden="true">{tasks.length}</span>}
                  <span className="plan-day-previews" aria-hidden="true">
                    {tasks.slice(0, 2).map((task) => <span key={task.id} data-completed={task.completed}>{task.title}</span>)}
                    {tasks.length > 2 && <small>+{tasks.length - 2} 项</small>}
                  </span>
                </button>
              );
            })}
          </div>
        </section>
        <div className="plan-rail">
          <section className="card plan-agenda" aria-labelledby="plan-agenda-title">
            <header className="plan-agenda-header">
              <p>{selected === today ? "今日安排" : "当日安排"}</p>
              <h2 id="plan-agenda-title">{formatPlanDate(selected, true)}</h2>
            </header>
            {!current && <p className="plan-agenda-status" role="status">正在读取计划…</p>}
            {current?.error && <p className="error" role="alert">{current.error} <button className="text-button" type="button"
              onClick={reloadCalendar}>重试</button></p>}
            {error && <p className="error" role="alert">{error}</p>}
            {message && <p className="plan-agenda-status" role="status">{message}</p>}
            {current && !current.error && <PlanDay key={selected} selected={selected} tasks={selectedTasks}
              selectedTaskId={selectedTaskId} working={working} changeTask={changeTask} />}
          </section>
          <ChecklistStudyPlan noteRef={note} state={studyPlan} today={today} disabled={working}
            navigationError={taskNavigationError} onGenerate={generateStudyPlan} onOpenTask={(id) => void openStudyTask(id)} />
        </div>
      </div>
    </main>
  );
}

function PlanDay({ selected, tasks, selectedTaskId, working, changeTask }: {
  selected: string;
  tasks: PlanTask[];
  selectedTaskId: string | null;
  working: boolean;
  changeTask: (method: string, id?: string, data?: object) => Promise<boolean>;
}) {
  const [editing, setEditing] = useState<PlanTask | "new" | null>(null);
  const focusedTask = useRef<HTMLLIElement>(null);
  const task = editing && editing !== "new" ? editing : null;
  const completed = tasks.filter((item) => item.completed).length;
  const focusedId = tasks.find((item) => item.id === selectedTaskId)?.id;

  useEffect(() => {
    if (!focusedId) return;
    focusedTask.current?.focus({ preventScroll: true });
    focusedTask.current?.scrollIntoView({ block: "nearest" });
  }, [focusedId]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const data = {
      title: String(fields.get("title") ?? "").trim(),
      due_on: String(fields.get("due_on") ?? ""),
      notes: String(fields.get("notes") ?? "").trim(),
      assessed: fields.has("assessed"),
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
    };
    if (await changeTask(task ? "PUT" : "POST", task?.id, data)) setEditing(null);
  }

  async function remove(item: PlanTask) {
    if (window.confirm(`删除计划「${item.title}」？`) && await changeTask("DELETE", item.id) && task?.id === item.id) {
      setEditing(null);
    }
  }

  return (
    <>
      <div className="plan-day-summary">
        <span>{tasks.length ? `${completed} / ${tasks.length} 项已完成` : "当天暂无计划"}</span>
        {!editing && <button className="primary" type="button" disabled={working} onClick={() => setEditing("new")}>＋ 新建任务</button>}
      </div>
      {selectedTaskId && !focusedId && <p className="plan-agenda-status" role="status">在该日期未找到这项任务。</p>}
      {editing && <form key={task?.id ?? "new"} className="plan-task-form" aria-label={task ? "编辑任务" : "新建任务"} onSubmit={(event) => void save(event)}>
        <label className="input-group">任务名称
          <input name="title" defaultValue={task?.title ?? ""} autoFocus required maxLength={120} placeholder="例如：完成动态规划练习"
            disabled={working} onChange={(event) => event.currentTarget.setCustomValidity(event.currentTarget.value.trim() ? "" : "请输入任务名称。")} />
        </label>
        <label className="input-group">计划日期
          <input type="date" name="due_on" defaultValue={selected} min="0001-01-01" max="9999-12-31" required disabled={working} />
        </label>
        <label className="input-group">备注（可选）
          <textarea name="notes" defaultValue={task?.notes ?? ""} maxLength={1000} rows={3} disabled={working} />
        </label>
        <label className="plan-task-title">
          <input type="checkbox" name="assessed" defaultChecked={task?.assessed ?? false} disabled={working} />
          计入按期完成评估
        </label>
        <div className="actions">
          <button className="primary" type="submit" disabled={working}>{working ? "保存中…" : "保存任务"}</button>
          <button className="secondary" type="button" disabled={working} onClick={() => setEditing(null)}>取消</button>
        </div>
      </form>}
      {tasks.length > 0 && <ul className="plan-task-list">
        {tasks.map((item) => <li key={item.id} className="plan-task" data-selected={item.id === focusedId}
          ref={item.id === focusedId ? focusedTask : undefined} tabIndex={item.id === focusedId ? -1 : undefined}>
          <label className="plan-task-title" data-completed={item.completed}>
            <input type="checkbox" checked={item.completed} disabled={working}
              onChange={(event) => void changeTask("PATCH", item.id, { completed: event.currentTarget.checked })} />
            <span>{item.title}</span>
          </label>
          {item.notes && <p className="plan-task-notes">{item.notes}</p>}
          <div className="plan-task-actions">
            <button type="button" className="text-button" disabled={working} aria-label={`编辑 ${item.title}`} onClick={() => setEditing(item)}>编辑</button>
            <button type="button" className="text-button" disabled={working} aria-label={`删除 ${item.title}`} onClick={() => void remove(item)}>删除</button>
          </div>
        </li>)}
      </ul>}
    </>
  );
}
