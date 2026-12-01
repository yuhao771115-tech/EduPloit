import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import { HistoryDeleteButton, useHistoryDeletion } from "./HistoryDelete";
import { PromptInput } from "./PromptInput";
import { WorkspaceHeader } from "./WorkspaceHeader";

export type MediaKind = "image" | "video";
type Ratio = "1:1" | "16:9" | "9:16";
type Status = "submitting" | "queued" | "running" | "succeeded" | "failed";
type Job = {
  id: string; kind: MediaKind; prompt: string; ratio: Ratio; duration: number | null;
  status: Status; error: string | null; created_at: string; updated_at: string;
};

const api = "/media/jobs";
const ratioOptions: Ratio[] = ["1:1", "16:9", "9:16"];
const statusText: Record<Status, string> = {
  submitting: "提交中", queued: "排队中", running: "生成中", succeeded: "已生成", failed: "生成失败",
};
const example = {
  image: "绘制一张关于光合作用的教学插图，突出阳光、叶片和水分的关系，使用清晰的扁平插画风格。",
  video: "用一段连续镜头展示一颗水滴落入平静水面，缓慢推近并突出逐渐扩散的涟漪。",
};

function active(job: Job) {
  return job.status === "submitting" || job.status === "queued" || job.status === "running";
}

function mergeJobs(current: Job[], incoming: Job[]) {
  const jobs = new Map(current.map((job) => [job.id, job]));
  for (const job of incoming) {
    const previous = jobs.get(job.id);
    if (!previous || job.updated_at >= previous.updated_at) jobs.set(job.id, job);
  }
  return [...jobs.values()].sort((left, right) => right.created_at.localeCompare(left.created_at)).slice(0, 50);
}

export function MediaWorkspace({ kind, onSessionExpired }: { kind: MediaKind; onSessionExpired: () => void }) {
  const video = kind === "video";
  const name = video ? "视频" : "图片";
  const [prompt, setPrompt] = useState("");
  const [ratio, setRatio] = useState<Ratio>(video ? "16:9" : "1:1");
  const [duration, setDuration] = useState<5 | 10>(5);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [historyLoading, setHistoryLoading] = useState(true);
  const deletion = useHistoryDeletion(onSessionExpired);
  const historyRevision = useRef(0);
  const attempt = useRef<string | null>(null);
  const inFlight = useRef(false);
  const navigation = useRef<AbortController | null>(null);
  const hasActive = jobs.some(active);
  const item = jobs.find((job) => job.id === selected) ?? jobs[0];
  const fileUrl = item?.status === "succeeded" ? `/api/profile-demo${api}/${item.id}/file` : null;

  useEffect(() => {
    const controller = new AbortController();
    navigation.current = controller;
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let waiting = false;
    async function refresh() {
      if (waiting) return;
      waiting = true;
      const revision = historyRevision.current;
      try {
        const next = await demoRequest<Job[]>(`${api}?kind=${kind}`, "GET", undefined, controller.signal);
        if (!controller.signal.aborted) {
          if (revision === historyRevision.current) setJobs(next);
          setHistoryError("");
        }
      } catch (failure) {
        if (controller.signal.aborted) return;
        if (failure instanceof DemoApiError && failure.status === 401) onSessionExpired();
        else setHistoryError("暂时无法读取生成记录，正在重试。");
      } finally {
        waiting = false;
        if (!controller.signal.aborted) setHistoryLoading(false);
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), hasActive ? 4000 : 20000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [kind, hasActive, onSessionExpired]);

  function updatePrompt(value: string) {
    setPrompt(value);
    attempt.current = null;
    setError("");
  }

  function usePrompt(job: Job) {
    updatePrompt(job.prompt);
    setRatio(job.ratio);
    if (job.duration === 5 || job.duration === 10) setDuration(job.duration);
  }

  function deleteJob(id: string) {
    void deletion.remove(`${api}/${id}?kind=${kind}`, () => {
      historyRevision.current += 1;
      setJobs((current) => current.filter((job) => job.id !== id));
      setSelected((current) => current === id ? null : current);
      attempt.current = null;
    });
  }

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current || deletion.deleting || !prompt.trim()) return;
    inFlight.current = true;
    setSubmitting(true);
    setError("");
    const signal = navigation.current?.signal;
    try {
      const requestId = attempt.current ?? crypto.randomUUID();
      attempt.current = requestId;
      const job = await demoRequest<Job>(api, "POST", {
        kind, request_id: requestId, prompt: prompt.trim(), ratio, duration: video ? duration : null,
      }, signal);
      if (signal?.aborted) return;
      historyRevision.current += 1;
      setJobs((current) => mergeJobs(current, [job]));
      setSelected(job.id);
      attempt.current = null;
    } catch (failure) {
      if (signal?.aborted) return;
      if (failure instanceof DemoApiError && failure.status === 401) onSessionExpired();
      else setError(failure instanceof DemoApiError ? failure.message : "任务提交失败，原描述已保留，可以重试。");
    } finally {
      inFlight.current = false;
      if (!signal?.aborted) setSubmitting(false);
    }
  }

  return (
    <main className="workspace media-workspace">
      <WorkspaceHeader title={`${name}生成智能体`} tone="create" size="compact"
        description={video ? "描述场景与动作，设定比例和时长，再预览短视频。" : "描述主体与构图，生成教学插图、封面或示意图。"}
        actions={<Link className="secondary workspace-hero-link" to="/agents">返回智能体工具</Link>} />
      <div className="media-grid">
        <div className="media-sidebar">
          <form className="card media-form" onSubmit={(event) => void generate(event)}>
            <h2>创作需求</h2>
            <PromptInput label={`${name}生成描述`} placeholder={video ? "描述场景、动作和你想要的镜头…" : "描述画面主体、构图和你想要的风格…"}
              rows={5} maxLength={video ? 1500 : 2100} value={prompt} disabled={submitting} scope={kind}
              context={`画面比例 ${ratio}${video ? `，时长 ${duration} 秒` : ""}。`}
              onChange={updatePrompt} onSessionExpired={onSessionExpired} />
            {!prompt && <button className="text-button media-example" type="button" disabled={submitting} onClick={() => updatePrompt(example[kind])}>
              使用示例描述
            </button>}
            <div className="media-options">
              <label>画面比例
                <select value={ratio} disabled={submitting} onChange={(event) => { setRatio(event.target.value as Ratio); attempt.current = null; }}>
                  {ratioOptions.map((value) => <option key={value} value={value}>{value}</option>)}
                </select>
              </label>
              {video && <label>时长
                <select value={duration} disabled={submitting} onChange={(event) => { setDuration(event.target.value === "10" ? 10 : 5); attempt.current = null; }}>
                  <option value={5}>5 秒</option><option value={10}>10 秒</option>
                </select>
              </label>}
            </div>
            {error && <p className="error" role="alert">{error}</p>}
            <button className="primary media-generate" type="submit" disabled={submitting || deletion.deleting || !prompt.trim()}>
              {submitting ? "正在提交…" : `生成${name}`}
            </button>
          </form>
          <section className="card media-history" aria-labelledby="media-history-title">
            <h2 id="media-history-title">生成记录</h2>
            {historyError && <p className="prompt-feedback" role="status">{historyError}</p>}
            {deletion.error && <p className="error" role="alert">{deletion.error}</p>}
            {!historyError && !jobs.length && <p className="profile-muted">{historyLoading ? "正在读取…" : "生成任务会显示在这里。"}</p>}
            <div className="media-history-list">
              {jobs.map((job) => <div className="history-row" key={job.id}>
                <button className="history-entry media-history-entry" type="button"
                  aria-current={item?.id === job.id ? "true" : undefined} onClick={() => setSelected(job.id)} title={job.prompt}>
                  <span>{job.prompt}</span><small>{statusText[job.status]}</small>
                </button>
                <HistoryDeleteButton title={job.prompt} disabled={submitting || deletion.deleting}
                  confirmation={active(job) ? "从历史记录移除这条任务？后台生成会继续。" : undefined}
                  onDelete={() => deleteJob(job.id)} />
              </div>)}
            </div>
          </section>
        </div>
        <section className="card media-result" aria-labelledby="media-result-title">
          <header className="media-result-header">
            <h2 id="media-result-title">{name}预览</h2>
            {fileUrl && <a className="primary media-download" href={`${fileUrl}?download=true`}>下载{name}</a>}
          </header>
          <div className={`media-stage${fileUrl ? " media-stage-ready" : ""}`}>
            {fileUrl && (video
              ? <video key={fileUrl} src={fileUrl} controls preload="metadata" aria-label="生成的视频" />
              : <img key={fileUrl} src={fileUrl} alt={item?.prompt ?? "生成的图片"} />)}
            {!fileUrl && <div className="media-stage-message" role="status">
              <strong>{item ? statusText[item.status] : `等待生成首个${name}`}</strong>
              <p>{item?.error ?? (item && active(item) ? "任务正在后台处理，完成后作品会显示在这里。" : "提交创作需求后可在这里预览和下载。")}</p>
            </div>}
          </div>
          {item && <div className="media-result-summary">
            <p>{item.prompt}</p>
            <button type="button" className="text-button" disabled={submitting} onClick={() => usePrompt(item)}>使用这段描述</button>
          </div>}
        </section>
      </div>
    </main>
  );
}
