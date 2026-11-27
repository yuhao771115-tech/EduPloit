import { lazy, Suspense, useEffect, useId, useRef, useState } from "react";
import { DemoApiError, demoRequest } from "./demoApi";
import type { Graph } from "./KnowledgeGraphWorkspace";
import { TutorHandoutDialog } from "./TutorHandout";
import type { Handout } from "./TutorHandout";
import "./courseResources.css";

const KnowledgeGraphPanels = lazy(() => import("./KnowledgeGraphWorkspace")
  .then(({ KnowledgeGraphPanels }) => ({ default: KnowledgeGraphPanels })));

const kinds = ["handout", "graph", "video"] as const;
type Kind = typeof kinds[number];
type Status = "queued" | "running" | "succeeded" | "failed" | "cancelled";
const labels: Record<Kind, string> = { handout: "图文讲义", graph: "知识图谱", video: "讲解视频" };
const statuses: Record<Status, string> = {
  queued: "等待生成", running: "正在生成", succeeded: "可查看", failed: "生成失败", cancelled: "已取消",
};
const videoStages: Record<string, string> = { queued: "等待合成", voicing: "正在配音", rendering: "正在合成" };

export type CourseBundleReference = {
  id: string;
  plan: { course: string; topic: string; scope: "overview" | "topic"; preferred: Kind; requested: Kind[] };
};

type Card = {
  kind: Kind;
  status: Status;
  stage?: string | null;
  error?: string | null;
  handout?: Handout | null;
  graph?: Graph | null;
  video_id?: string | null;
};

type Bundle = CourseBundleReference & { cards: Card[] };

function ResourceViewer({ card, topic, onClose }: { card: Card; topic: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [nodeId, setNodeId] = useState<string | null>(null);
  const handout = card.handout;

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  if (handout) return <TutorHandoutDialog handout={handout} onClose={onClose} />;
  return <dialog ref={dialog} className={`handout-dialog course-viewer course-viewer-${card.kind}`} aria-labelledby={titleId}
    onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <header className="handout-toolbar">
      <h2 id={titleId}>{topic} · {labels[card.kind]}</h2>
      <button type="button" className="secondary" onClick={onClose}>关闭</button>
    </header>
    {card.graph && <div className="kg-workspace">
      <Suspense fallback={<p role="status">正在打开图谱…</p>}>
        <KnowledgeGraphPanels graph={card.graph} nodeId={nodeId} select={setNodeId} embedded />
      </Suspense>
    </div>}
    {card.video_id && <video src={`/api/profile-demo/lesson-videos/jobs/${encodeURIComponent(card.video_id)}/file`}
      controls preload="metadata" aria-label={`${topic}讲解视频`} />}
  </dialog>;
}

export function CourseResources({ reference, onSessionExpired }: {
  reference: CourseBundleReference;
  onSessionExpired: () => void;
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

  return <section className="course-resources" aria-label={`${plan.topic}学习资源`}>
    <header>
      <h3>{plan.topic}</h3>
      <span>{plan.scope === "overview" ? "课程概览" : "知识点详解"}</span>
      {cards.length > 1 && cards.some((card) => card.kind === plan.preferred) &&
        <p>建议先看{labels[plan.preferred]}</p>}
    </header>
    <ul className="course-resource-list">
      {cards.map((card) => <li key={card.kind} className="course-resource-card" data-status={card.status}>
        <strong>{labels[card.kind]}</strong>
        <span className="course-resource-status" role="status">{(card.stage && videoStages[card.stage]) || statuses[card.status]}</span>
        {card.status === "succeeded" && <button className="secondary" type="button" onClick={() => setView(card)}
          aria-label={`查看${plan.topic}${labels[card.kind]}`}>查看</button>}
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
    {view && <ResourceViewer card={view} topic={plan.topic} onClose={() => setView(null)} />}
  </section>;
}
