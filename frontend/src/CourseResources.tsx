import { lazy, Suspense, useEffect, useId, useRef, useState } from "react";
import { DemoApiError, demoRequest } from "./demoApi";
import { EmbeddedCoursePractice } from "./CoursePracticeWorkspace";
import type { Graph } from "./KnowledgeGraphWorkspace";
import { TutorHandoutDialog } from "./TutorHandout";
import type { Handout } from "./TutorHandout";
import { resourceNames, type ResourceKind } from "./studyActivity";
import "./courseResources.css";

const KnowledgeGraphPanels = lazy(() => import("./KnowledgeGraphWorkspace")
  .then(({ KnowledgeGraphPanels }) => ({ default: KnowledgeGraphPanels })));

const kinds = ["handout", "graph", "video", "practice", "reading"] as const;
type Kind = typeof kinds[number];
type Status = "queued" | "running" | "succeeded" | "failed" | "cancelled";
const labels = { ...resourceNames, practice: "训练题单" };
const statuses: Record<Status, string> = {
  queued: "等待生成", running: "正在生成", succeeded: "可查看", failed: "生成失败", cancelled: "已取消",
};
const videoStages: Record<string, string> = { queued: "等待合成", voicing: "正在配音", rendering: "正在合成" };

export type CourseBundleReference = {
  id: string;
  plan: { course: string; topic: string; scope: "overview" | "topic"; preferred: Kind; requested: Kind[] };
};

type ReadingStep = {
  source: {
    chunk_id: string; topic: string; section: string; work: string; url: string;
    authors: string | null; edition: string | null; language: string | null;
    license_url: string | null; attribution: string | null;
  };
  reason: string;
  focus: string[];
  minutes: number;
};

type Card = {
  kind: Kind;
  status: Status;
  stage?: string | null;
  error?: string | null;
  handout?: Handout | null;
  graph?: Graph | null;
  video_id?: string | null;
  practice_id?: string | null;
  reading?: { steps: ReadingStep[] } | null;
  completed?: boolean;
};

type Bundle = CourseBundleReference & { cards: Card[] };

function ReadingGuide({ steps }: { steps: ReadingStep[] }) {
  return <div className="course-reading-guide">
    <p className="course-reading-total">按下列顺序阅读 · 预计 {steps.reduce((total, step) => total + step.minutes, 0)} 分钟</p>
    <ol className="course-reading-steps">
      {steps.map(({ source, reason, focus, minutes }) => <li key={source.chunk_id}>
        <div className="course-reading-heading">
          <h3>{source.section}</h3>
          <span>约 {minutes} 分钟{source.language === "en" && " · 英文原文"}</span>
        </div>
        <p className="course-reading-source"><cite>{source.work}</cite>{source.topic !== source.section && ` · ${source.topic}`}</p>
        <p>{reason}</p>
        <ul className="course-reading-focus">{focus.map((point, index) => <li key={index}>{point}</li>)}</ul>
        <footer>
          <small>{[source.authors, source.edition, source.attribution].filter(Boolean).join(" · ")}</small>
          {source.license_url && <a href={source.license_url} target="_blank" rel="noreferrer">许可</a>}
          <a className="secondary" href={source.url} target="_blank" rel="noreferrer"
            aria-label={`打开原文：${source.section}`}>打开原文 <span aria-hidden="true">↗</span></a>
        </footer>
      </li>)}
    </ol>
  </div>;
}

function ResourceViewer({ card, topic, onClose, complete, onSessionExpired, onPracticeSubmitted }: {
  card: Card; topic: string; onClose: () => void; complete: () => Promise<void>;
  onSessionExpired: () => void; onPracticeSubmitted: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [nodeId, setNodeId] = useState<string | null>(null);
  const handout = card.handout;
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  async function markComplete() {
    if (saving || card.completed) return;
    setSaving(true);
    setError("");
    try {
      await complete();
    } catch (reason) {
      setError(reason instanceof DemoApiError ? reason.message : "无法保存学习进度，请重试。");
    } finally {
      setSaving(false);
    }
  }

  const completion = <>
    {error && <span className="error" role="status">{error}</span>}
    <button className="secondary" type="button" disabled={saving || card.completed} onClick={() => void markComplete()}>
      {card.completed ? "已学完" : saving ? "保存中…" : "标记学完"}
    </button>
  </>;
  if (handout) return <TutorHandoutDialog handout={handout} onClose={onClose} actions={completion} />;
  return <dialog ref={dialog} className={`handout-dialog course-viewer course-viewer-${card.kind}`} aria-labelledby={titleId}
    onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <header className="handout-toolbar">
      <h2 id={titleId}>{topic} · {labels[card.kind]}</h2>
      <div className="resource-viewer-actions">
        {card.kind !== "practice" && completion}
        <button type="button" className="secondary" onClick={onClose}>关闭</button>
      </div>
    </header>
    {card.graph && <div className="kg-workspace">
      <Suspense fallback={<p role="status">正在打开图谱…</p>}>
        <KnowledgeGraphPanels graph={card.graph} nodeId={nodeId} select={setNodeId} embedded />
      </Suspense>
    </div>}
    {card.video_id && <video src={`/api/profile-demo/lesson-videos/jobs/${encodeURIComponent(card.video_id)}/file`}
      controls preload="metadata" aria-label={`${topic}讲解视频`} />}
    {card.practice_id && <EmbeddedCoursePractice setId={card.practice_id} onSessionExpired={onSessionExpired}
      onSubmitted={onPracticeSubmitted} />}
    {card.reading && <ReadingGuide steps={card.reading.steps} />}
  </dialog>;
}

export function CourseResources({ reference, onSessionExpired, onView }: {
  reference: CourseBundleReference;
  onSessionExpired: () => void;
  onView: (value: { bundleId: string; kind: ResourceKind } | null) => void;
}) {
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [view, setView] = useState<Card | null>(null);
  const [loadError, setLoadError] = useState("");
  const [retryError, setRetryError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [retrying, setRetrying] = useState<Kind | null>(null);
  const retryRequest = useRef<AbortController | null>(null);
  const path = `/course-resources/${encodeURIComponent(reference.id)}`;
  const { plan } = reference;
  const cards: Card[] = bundle?.cards ?? kinds.filter((kind) => !plan.requested.length || plan.requested.includes(kind))
    .map((kind) => ({ kind, status: "queued" }));

  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    async function load() {
      try {
        const next = await demoRequest<Bundle>(path, "GET", undefined, controller.signal);
        if (controller.signal.aborted) return;
        setBundle(next);
        setLoadError("");
        if (next.cards.some(({ status }) => status === "queued" || status === "running")) {
          timer = window.setTimeout(() => void load(), 3000);
        }
      } catch (reason) {
        if (controller.signal.aborted) return;
        if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
        else setLoadError("暂时无法更新资源进度。");
      }
    }
    void load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [path, refresh, onSessionExpired]);

  useEffect(() => () => retryRequest.current?.abort(), []);

  async function retry(kind: Kind) {
    if (retryRequest.current) return;
    const controller = new AbortController();
    retryRequest.current = controller;
    setRetrying(kind);
    setRetryError("");
    try {
      await demoRequest<Bundle>(`${path}/${kind}/retry`, "POST", undefined, controller.signal);
      if (!controller.signal.aborted) setRefresh((value) => value + 1);
    } catch (reason) {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setRetryError("暂时无法重新生成，请稍后重试。");
    } finally {
      retryRequest.current = null;
      if (!controller.signal.aborted) setRetrying(null);
    }
  }

  function open(card: Card) {
    setView(card);
    if (card.kind === "practice") return;
    onView({ bundleId: reference.id, kind: card.kind });
    if (cards.filter((item) => item.kind !== "practice" && item.status === "succeeded").length >= 2) {
      void demoRequest(`/profile-activity/choices/${reference.id}`, "POST", { kind: card.kind }).catch(() => {});
    }
  }

  async function complete(card: Card) {
    try {
      await demoRequest(`/profile-activity/completions/${reference.id}`, "POST", { kind: card.kind });
      setView((current) => current?.kind === card.kind ? { ...current, completed: true } : current);
      setBundle((current) => current && {
        ...current, cards: current.cards.map((item) => item.kind === card.kind ? { ...item, completed: true } : item),
      });
    } catch (reason) {
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      throw reason;
    }
  }

  return <section className="course-resources" aria-label={`${plan.topic}学习资源`}>
    <header>
      <h3>{plan.topic}</h3>
      <span>{plan.scope === "overview" ? "课程概览" : "知识点详解"}</span>
      {cards.length > 1 && cards.some((card) => card.kind === plan.preferred && card.status === "succeeded") &&
        <p>建议先看{labels[plan.preferred]}</p>}
    </header>
    <ul className="course-resource-list">
      {cards.map((card) => <li key={card.kind} className="course-resource-card" data-status={card.status}>
        <strong>{labels[card.kind]}</strong>
        <span className="course-resource-status" role="status">
          {card.kind === "practice" && card.status === "succeeded" ? (card.completed ? "已提交" : "可作答")
            : card.completed ? "已学完" : (card.stage && videoStages[card.stage]) || statuses[card.status]}
        </span>
        {card.status === "succeeded" && <button className="secondary" type="button" onClick={() => open(card)}
          aria-label={`查看${plan.topic}${labels[card.kind]}`}>{card.kind === "practice" ? (card.completed ? "看解析" : "开始作答") : "查看"}</button>}
        {card.status === "failed" && <>
          {card.error && <p>{card.error}</p>}
          <button className="secondary" type="button" disabled={retrying !== null}
            aria-label={`重试${labels[card.kind]}`} onClick={() => void retry(card.kind)}>{retrying === card.kind ? "正在重试…" : "重试"}</button>
        </>}
      </li>)}
    </ul>
    {loadError && <div className="course-refresh">
      <p role="alert">{loadError}</p>
      <button type="button" className="text-button" onClick={() => { setLoadError(""); setRefresh((value) => value + 1); }}>刷新进度</button>
    </div>}
    {retryError && <p className="error" role="alert">{retryError}</p>}
    {view && <ResourceViewer card={view} topic={plan.topic} complete={() => complete(view)}
      onSessionExpired={onSessionExpired} onPracticeSubmitted={() => setRefresh((value) => value + 1)}
      onClose={() => { setView(null); onView(null); }} />}
  </section>;
}
