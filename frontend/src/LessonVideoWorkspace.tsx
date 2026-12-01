import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import { HistoryDeleteButton, useHistoryDeletion } from "./HistoryDelete";
import { WorkspaceHeader } from "./WorkspaceHeader";
import "./lessonVideo.css";

const api = "/lesson-videos";
const assetBase = "/api/profile-demo" + api;
const example = "我知道队列先进先出，但没弄懂广度优先搜索为什么能找到无权图的最短路径。请用小图和代码演示。";
const presenters = [
  { id: "male", name: "男助教", voice: "晨煦" },
  { id: "female", name: "女助教", voice: "芊悦" },
] as const;
type Presenter = typeof presenters[number]["id"];
type Status = "queued" | "planning" | "voicing" | "rendering" | "succeeded" | "failed";
type Job = {
  id: string; prompt: string; presenter: Presenter; status: Status; error: string | null; updated_at: string;
  created_at: string; duration_seconds: number | null; plan: { title: string } | null;
};
const statusText: Record<Status, string> = {
  queued: "等待生成", planning: "正在编排讲解内容", voicing: "正在合成助教配音",
  rendering: "正在合成画面与字幕", succeeded: "已生成", failed: "生成失败",
};

function active(job: Job) {
  return job.status !== "succeeded" && job.status !== "failed";
}

function mergeJobs(previous: Job[], incoming: Job[]) {
  const jobs = new Map(previous.map((job) => [job.id, job]));
  for (const job of incoming) {
    if (job.updated_at >= (jobs.get(job.id)?.updated_at ?? "")) jobs.set(job.id, job);
  }
  return [...jobs.values()].sort((left, right) => right.created_at.localeCompare(left.created_at)).slice(0, 50);
}

export function LessonVideoWorkspace({ onSessionExpired }: { onSessionExpired: () => void }) {
  const [prompt, setPrompt] = useState("");
  const [presenter, setPresenter] = useState<Presenter>("male");
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const deletion = useHistoryDeletion(onSessionExpired);
  const historyRevision = useRef(0);
  const pending = useRef(false);
  const requestId = useRef<string | null>(null);
  const navigation = useRef<AbortController | null>(null);
  const historyControl = useRef<HTMLDivElement>(null);
  const historyButton = useRef<HTMLButtonElement>(null);
  const hasActive = jobs.some(active);
  const chosen = presenters.find((item) => item.id === presenter)!;
  const job = jobs.find((item) => item.id === selected) ?? jobs[0];
  const file = job?.status === "succeeded" ? `${assetBase}/jobs/${job.id}/file` : null;

  useEffect(() => {
    const controller = new AbortController();
    navigation.current = controller;
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!historyOpen) return;
    function closeOutside(event: PointerEvent) {
      if (event.target instanceof Node && !historyControl.current?.contains(event.target)) setHistoryOpen(false);
    }
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setHistoryOpen(false);
        historyButton.current?.focus();
      }
    }
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [historyOpen]);

  useEffect(() => {
    const controller = new AbortController();
    let running = false;
    async function refresh() {
      if (running) return;
      running = true;
      const revision = historyRevision.current;
      try {
        const history = await demoRequest<Job[]>(`${api}/jobs`, "GET", undefined, controller.signal);
        if (!controller.signal.aborted) {
          if (revision === historyRevision.current) setJobs(history);
          setHistoryError("");
        }
      } catch (failure) {
        if (controller.signal.aborted) return;
        if (failure instanceof DemoApiError && failure.status === 401) onSessionExpired();
        else setHistoryError("暂时无法读取生成记录，正在重试。");
      } finally {
        running = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), hasActive ? 2300 : 15000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [hasActive, onSessionExpired]);

  function changeRequest(nextPrompt: string, nextPresenter: Presenter = presenter) {
    setPrompt(nextPrompt);
    setPresenter(nextPresenter);
    setError("");
    requestId.current = null;
  }

  function deleteJob(id: string) {
    void deletion.remove(`${api}/jobs/${id}`, () => {
      historyRevision.current += 1;
      setJobs((current) => current.filter((job) => job.id !== id));
      setSelected((current) => current === id ? null : current);
      requestId.current = null;
    });
  }

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending.current || deletion.deleting || prompt.trim().length < 2) return;
    pending.current = true;
    setSubmitting(true);
    setError("");
    const signal = navigation.current?.signal;
    try {
      requestId.current ??= crypto.randomUUID();
      const submitted = await demoRequest<Job>(`${api}/jobs`, "POST", {
        request_id: requestId.current, prompt: prompt.trim(), presenter,
      }, signal);
      if (signal?.aborted) return;
      historyRevision.current += 1;
      setJobs((items) => mergeJobs(items, [submitted]));
      setSelected(submitted.id);
      requestId.current = null;
    } catch (failure) {
      if (signal?.aborted) return;
      if (failure instanceof DemoApiError && failure.status === 401) onSessionExpired();
      else setError(failure instanceof DemoApiError ? failure.message : "暂时无法提交视频任务，请重试。");
    } finally {
      pending.current = false;
      if (!signal?.aborted) setSubmitting(false);
    }
  }

  return (
    <main className="workspace media-workspace lesson-workspace">
      <WorkspaceHeader title="知识点讲解视频智能体" tone="study" size="compact"
        description="描述你卡住的知识点，选择一位助教，生成带字幕和步骤演示的微课。"
        actions={<>
          <div className="lesson-history-control" ref={historyControl}>
            <button type="button" className="secondary lesson-history-button" ref={historyButton}
              aria-expanded={historyOpen} aria-controls="lesson-history"
              onClick={() => setHistoryOpen((open) => !open)}>
              生成记录<span className="lesson-history-caret" aria-hidden="true" />
            </button>
            <section className="card lesson-history-popover" id="lesson-history" aria-label="生成记录" hidden={!historyOpen}>
              {historyError && <p className="prompt-feedback" role="status">{historyError}</p>}
              {deletion.error && <p className="error" role="alert">{deletion.error}</p>}
              {!historyError && !jobs.length && <p className="profile-muted">{loading ? "正在读取…" : "暂无生成记录。"}</p>}
              {jobs.length > 0 && <div className="media-history-list">
                {jobs.map((item) => (
                  <div className="history-row" key={item.id}>
                    <button className="history-entry media-history-entry" type="button"
                      aria-current={job?.id === item.id ? "true" : undefined}
                      onClick={() => {
                        setSelected(item.id);
                        setHistoryOpen(false);
                        historyButton.current?.focus();
                      }}>
                      <span>{item.plan?.title ?? item.prompt}</span><small>{statusText[item.status]}</small>
                    </button>
                    <HistoryDeleteButton title={item.plan?.title ?? item.prompt} disabled={submitting || deletion.deleting}
                      confirmation={active(item) ? "从历史记录移除这条任务？后台生成会继续。" : undefined}
                      onDelete={() => deleteJob(item.id)} />
                  </div>
                ))}
              </div>}
            </section>
          </div>
          <Link className="secondary workspace-hero-link" to="/agents">返回智能体工具</Link>
        </>} />
      <div className="media-grid lesson-grid">
        <form className="card media-form lesson-form" onSubmit={(event) => void generate(event)}>
          <h2>讲解需求</h2>
          <label className="input-group lesson-request">
            <span>想听讲解的知识点</span>
            <textarea rows={4} value={prompt} maxLength={1000} disabled={submitting}
              placeholder="例如：我懂队列，想知道 BFS 为什么能求无权图的最短路径。"
              onChange={(event) => changeRequest(event.target.value)} />
          </label>
          <button className="text-button lesson-example" type="button" disabled={submitting}
            onClick={() => changeRequest(example)}>使用 BFS 示例</button>
          <fieldset className="lesson-presenters" disabled={submitting}>
            <legend>选择讲解助教</legend>
            <div className="lesson-presenter-grid">
              {presenters.map((item) => (
                <label className="lesson-presenter" data-selected={presenter === item.id} key={item.id}>
                  <img alt="" width={72} height={72} src={`${assetBase}/presenters/${item.id}/image`} />
                  <span><strong>{item.name}</strong><small>{item.voice}</small></span>
                  <input type="radio" name="presenter" value={item.id} checked={presenter === item.id}
                    onChange={() => changeRequest(prompt, item.id)} />
                </label>
              ))}
            </div>
          </fieldset>
          <div className="lesson-voice">
            <span>试听{chosen.voice}</span>
            <audio key={presenter} aria-label={`试听${chosen.voice}配音`}
              src={`${assetBase}/presenters/${presenter}/sample`} controls preload="none" />
          </div>
          {error && <p className="error" role="alert">{error}</p>}
          <button type="submit" className="primary media-generate" disabled={submitting || prompt.trim().length < 2}>
            {submitting ? "正在提交…" : "生成讲解视频"}
          </button>
        </form>
        <section className="card media-result lesson-result" aria-labelledby="lesson-result-title">
          <header className="media-result-header">
            <h2 id="lesson-result-title">微课预览</h2>
            {file && <a className="primary media-download" href={file + "?download=true"}>下载 MP4</a>}
          </header>
          <div className={`media-stage lesson-stage${file ? " media-stage-ready" : ""}`}>
            {file ? <video key={file} src={file} controls preload="metadata" aria-label="讲解视频" /> :
              <div className="media-stage-message" role="status">
                <strong>{job ? statusText[job.status] : "等待首段讲解"}</strong>
                <p>{job?.error ?? (job && active(job) ? "生成在后台进行，可以稍后从记录中返回。" : "生成后可以在这里播放和下载。")}</p>
              </div>}
          </div>
          {job && <div className="lesson-current">
            <div className="lesson-current-title">
              <h3>{job.plan?.title ?? job.prompt}</h3>
              {job.duration_seconds !== null && <span className="profile-muted">{Math.round(job.duration_seconds)} 秒</span>}
            </div>
            {job.status === "failed" && <button className="text-button" type="button" disabled={submitting}
              onClick={() => changeRequest(job.prompt, job.presenter)}>重新使用这条需求</button>}
          </div>}
        </section>
      </div>
    </main>
  );
}
