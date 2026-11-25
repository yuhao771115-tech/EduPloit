import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import { formatPlanDate, localDate, planApi, planDatePath, reminderLabel } from "./planChecklist";
import type { PlanTask } from "./planChecklist";

export function PlanNotifications({ revision, onSessionExpired }: {
  revision: number;
  onSessionExpired: () => void;
}) {
  const navigate = useNavigate();
  const dialog = useRef<HTMLDialogElement>(null);
  const announced = useRef(new Set<string>());
  const [feed, setFeed] = useState<{ today: string; tasks: PlanTask[] } | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [readError, setReadError] = useState("");
  const [reading, setReading] = useState(false);
  const [reload, setReload] = useState(0);
  const [toast, setToast] = useState<{ count: number } | null>(null);
  const expireSession = useEffectEvent(() => onSessionExpired());

  useEffect(() => {
    let active: AbortController | null = null;
    function refresh() {
      if (document.hidden) return;
      active?.abort();
      const request = new AbortController();
      active = request;
      const today = localDate();
      void demoRequest<PlanTask[]>(`${planApi}/reminders?today=${today}`, "GET", undefined, request.signal)
        .then((tasks) => {
          if (request.signal.aborted) return;
          setFeed({ today, tasks });
          setLoadError(false);
          const unread = tasks.filter((task) => !task.reminder_read).map((task) => `${task.id}/${task.due_on}`);
          const count = unread.filter((key) => !announced.current.has(key)).length;
          announced.current = new Set(unread);
          if (count) setToast({ count });
        })
        .catch((reason) => {
          if (request.signal.aborted) return;
          if (reason instanceof DemoApiError && reason.status === 401) expireSession();
          else setLoadError(true);
        });
    }
    refresh();
    const timer = window.setInterval(refresh, 60_000);
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      active?.abort();
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [revision, reload]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 6500);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const tasks = feed?.tasks ?? [];
  const unread = tasks.filter((task) => !task.reminder_read);
  const toastCount = Math.min(toast?.count ?? 0, unread.length);

  async function readReminders(items: PlanTask[], date?: string) {
    if (reading) return;
    setReadError("");
    const seen = items.filter((task) => !task.reminder_read).map(({ id, due_on }) => ({ id, due_on }));
    if (seen.length && feed) {
      setReading(true);
      try {
        await demoRequest<void>(`${planApi}/reminders/read`, "POST", { today: feed.today, tasks: seen });
        const seenDates = new Map(seen.map((task) => [task.id, task.due_on]));
        setFeed((current) => current && {
          ...current, tasks: current.tasks.map((task) => seenDates.get(task.id) === task.due_on ? { ...task, reminder_read: true } : task),
        });
        setReload((current) => current + 1);
      } catch (reason) {
        if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
        else setReadError("无法标记已读，请重试。");
        return;
      } finally {
        setReading(false);
      }
    }
    if (date) {
      dialog.current?.close();
      navigate(planDatePath(date));
    }
  }

  return (
    <div className="plan-notifications">
      <button type="button" className="plan-notification-trigger" aria-haspopup="dialog"
        aria-label={unread.length ? `任务提醒，${unread.length} 条未读` : "任务提醒"}
        title="任务提醒" onClick={() => {
          setToast(null);
          setReadError("");
          setReload((current) => current + 1);
          dialog.current?.showModal();
        }}>
        <span className="plan-bell" aria-hidden="true" />
        {!!unread.length && <span className="plan-unread-count" aria-hidden="true">{unread.length > 99 ? "99+" : unread.length}</span>}
      </button>
      <dialog className="plan-notification-dialog" ref={dialog} aria-labelledby="plan-notification-title"
        onClick={(event) => { if (event.target === event.currentTarget) dialog.current?.close(); }}>
        <section>
          <header className="plan-notification-header">
            <div>
              <h2 id="plan-notification-title">任务提醒</h2>
              <p>今天及未来 7 天到期的未完成任务</p>
            </div>
            <button className="secondary plan-icon-button" type="button" aria-label="关闭提醒" onClick={() => dialog.current?.close()}>×</button>
          </header>
          {loadError && <p className="error" role="alert">无法读取任务提醒。<button className="text-button" type="button"
            onClick={() => setReload((current) => current + 1)}>重试</button></p>}
          {readError && <p className="error" role="alert">{readError}</p>}
          {!loadError && !feed && <p className="plan-notification-empty" role="status">正在读取提醒…</p>}
          {!loadError && feed && !tasks.length && <p className="plan-notification-empty">近期没有待完成的任务。</p>}
          {feed && tasks.length > 0 && <>
            <div className="plan-notification-summary">
              <span>{unread.length} 条未读</span>
              <button className="text-button" type="button" disabled={!unread.length || reading}
                onClick={() => void readReminders(unread)}>全部标为已读</button>
            </div>
            <ul className="plan-notification-list">
              {tasks.map((task) => <li key={task.id}>
                <button type="button" className="plan-notification-item" disabled={reading}
                  onClick={() => void readReminders([task], task.due_on)}>
                  <span className="plan-notification-dot" data-unread={!task.reminder_read} aria-hidden="true" />
                  <span className="plan-notification-copy">
                    <strong>{task.title}</strong>
                    <span>{formatPlanDate(task.due_on)} · {reminderLabel(task.due_on, feed.today)}{!task.reminder_read && " · 未读"}</span>
                  </span>
                  <span aria-hidden="true">›</span>
                </button>
              </li>)}
            </ul>
          </>}
        </section>
      </dialog>
      <div role="status" className={toastCount ? "plan-reminder-toast" : undefined}>
        {toastCount > 0 && <><strong>{toastCount} 项计划即将到期</strong><span>可在任务提醒中查看</span></>}
      </div>
    </div>
  );
}
