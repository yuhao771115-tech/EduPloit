import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import { HistoryDeleteButton, useHistoryDeletion } from "./HistoryDelete";
import { KnowledgeGraphCanvas } from "./KnowledgeGraphCanvas";
import type { RelationKind } from "./KnowledgeGraphCanvas";
import { PromptInput } from "./PromptInput";
import { WorkspaceHeader } from "./WorkspaceHeader";
import { tutorPath } from "./WorkspacePages";
import "./knowledgeGraph.css";

type Relation = { source: string; target: string; kind: RelationKind; reason: string; source_ids: string[] };
type Concept = {
  id: string;
  name: string;
  summary: string;
  skill_key?: string | null;
  source_ids: string[];
  details?: { definition: string; key_points: string[]; example: string } | null;
};
type Assessment = "unknown" | "demonstrated" | "needs_review";
export type Graph = {
  title: string;
  subject: string;
  version: string;
  root_id?: string | null;
  nodes: Concept[];
  relations: Relation[];
  sources: { id: string; title: string; excerpt: string }[];
  focus_ids: string[];
  recommended_ids: string[];
  assessments: Record<string, Assessment>;
};
type SavedView = { id: string; goal: string; graph: Graph };
type ViewSummary = { id: string; goal: string; title: string; created_at: string | null };

const api = "/knowledge-graphs";
const relationNames = { prerequisite: "先修于", contains: "包含", compare: "对比" } satisfies Record<Relation["kind"], string>;
const assessmentNames = { unknown: "待验证", demonstrated: "已有作答证据", needs_review: "建议复习" };
const detailTabs = ["知识内容", "相关知识", "资料出处"] as const;
const historyDate = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });

function graphCenter(graph: Graph): string {
  if (graph.focus_ids.length === 1) return graph.focus_ids[0];
  if (graph.focus_ids.length > 1) {
    const parent = graph.nodes.find(({ id }) => graph.focus_ids.every((target) => graph.relations.some((edge) =>
      edge.kind === "contains" && edge.source === id && edge.target === target)));
    if (parent) return parent.id;
  }
  return graph.root_id ?? graph.nodes[0].id;
}

function KnowledgeGraphHistory({ active, disabled, onSelect, onDeleted, onSessionExpired }: {
  active: string | null;
  disabled: boolean;
  onSelect: (id: string) => void;
  onDeleted: (id: string) => void;
  onSessionExpired: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const request = useRef<AbortController | null>(null);
  const [records, setRecords] = useState<ViewSummary[] | null>(null);
  const [error, setError] = useState("");
  const deletion = useHistoryDeletion(onSessionExpired);

  useEffect(() => () => request.current?.abort(), []);

  function load() {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setRecords(null);
    setError("");
    void demoRequest<ViewSummary[]>(`${api}/views`, "GET", undefined, controller.signal).then((views) => {
      if (!controller.signal.aborted) setRecords(views);
    }).catch((reason) => {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError("暂时无法读取历史记录。");
    });
  }

  return <>
    <button className="secondary" type="button" aria-haspopup="dialog" disabled={disabled}
      onClick={() => { dialog.current?.showModal(); load(); }}>历史记录</button>
    <dialog ref={dialog} className="kg-history" aria-labelledby="kg-history-title" onClose={() => {
      if (!dialog.current?.open) request.current?.abort();
    }}>
      <header className="kg-history-header">
        <h2 id="kg-history-title">历史记录</h2>
        <button className="secondary" type="button" onClick={() => dialog.current?.close()}>关闭</button>
      </header>
      {deletion.error && <p className="error" role="alert">{deletion.error}</p>}
      {error ? <div className="kg-history-message">
        <p className="error" role="alert">{error}</p><button className="secondary" type="button" onClick={load}>重试</button>
      </div> : !records ? <p className="profile-muted" role="status">正在读取历史记录…</p>
        : records.length === 0 ? <p className="profile-muted">还没有生成过图谱。</p>
        : <ul className="kg-history-list">{records.map(({ id, title, goal, created_at }) => (
          <li className="history-row" key={id}>
            <button className="history-entry" type="button" disabled={deletion.deleting} aria-current={id === active ? "true" : undefined}
              onClick={() => { dialog.current?.close(); onSelect(id); }}>
              <strong>{title}</strong>
              {goal !== title && <span>{goal}</span>}
              {created_at && <time dateTime={created_at}>{historyDate.format(new Date(created_at))}</time>}
            </button>
            <HistoryDeleteButton title={title} disabled={deletion.deleting} onDelete={() =>
              void deletion.remove(`${api}/views/${id}`, () => {
                setRecords((items) => items?.filter((item) => item.id !== id) ?? null);
                onDeleted(id);
              })} />
          </li>
        ))}</ul>}
    </dialog>
  </>;
}

function ConceptDetail({ graph, selected, select, embedded }: { graph: Graph; selected: Concept; select: (id: string) => void; embedded: boolean }) {
  const [tab, setTab] = useState<(typeof detailTabs)[number]>("知识内容");
  const relations = graph.relations.filter(({ source, target }) => source === selected.id || target === selected.id);
  const evidence = graph.sources.filter(({ id }) => selected.source_ids.includes(id));
  const tabs = evidence.length ? detailTabs : detailTabs.slice(0, 2);
  const workedExample = evidence.find(({ id }) => id === "worked_tree")?.excerpt ?? selected.details?.example;
  const definition = selected.details?.definition ?? selected.summary;
  const relatedPrompt = [
    `请生成《${selected.name}》图文讲义，附示意图和一道自测。`,
    `知识点：${definition}`,
    workedExample && `请沿用这个例子：${workedExample}`,
  ].filter(Boolean).join("\n");

  return <aside id="kg-point-detail" className="kg-detail card" aria-label="知识点详情">
    <div className="kg-detail-header">
      <h2>{selected.name}</h2>
      {selected.skill_key && <span className="kg-status">{assessmentNames[graph.assessments[selected.id] ?? "unknown"]}</span>}
    </div>
    <div className="kg-detail-tabs" role="group" aria-label="知识点详情类别">{tabs.map((item) => (
      <button key={item} type="button" aria-pressed={tab === item} onClick={() => setTab(item)}>{item}</button>
    ))}</div>
    {tab === "知识内容" && <div className="kg-knowledge">
      <section><h3>定义</h3><p>{definition}</p></section>
      {!!selected.details?.key_points.length && <section><h3>要点</h3><ul>{selected.details.key_points.map((point) => <li key={point}>{point}</li>)}</ul></section>}
      {selected.details?.example && <section className="kg-example"><h3>示例</h3><p>{selected.details.example}</p></section>}
    </div>}
    {tab === "相关知识" && <section className="kg-related" aria-label="相关知识点">
      {!relations.length && <p className="profile-muted">当前视图中没有其他相连的知识点。</p>}
      <ul>{relations.map((relation) => {
        const reverse = relation.target === selected.id;
        const other = graph.nodes.find(({ id }) => id === (reverse ? relation.source : relation.target));
        if (!other) return null;
        const label = reverse && relation.kind !== "compare" ? relation.kind === "prerequisite" ? "先学" : "上位主题" : relationNames[relation.kind];
        return <li key={`${relation.kind}-${other.id}`}>
          <button type="button" onClick={() => select(other.id)}><span>{label}</span><strong>{other.name}</strong><span aria-hidden="true">↗</span></button>
          <p>{relation.reason}</p>
          {relation.source_ids.length > 0 && <details><summary>关系依据</summary>{graph.sources.filter(({ id }) => relation.source_ids.includes(id)).map((source) => (
            <blockquote key={source.id}><strong>{source.title}</strong><p>{source.excerpt}</p></blockquote>
          ))}</details>}
        </li>;
      })}</ul>
    </section>}
    {tab === "资料出处" && <section className="kg-evidence" aria-label="知识点出处">{evidence.map((source) => (
      <blockquote key={source.id}><strong>{source.title}</strong><p>{source.excerpt}</p></blockquote>
    ))}</section>}
    {!embedded && <Link className="secondary kg-handout-link" to={{ pathname: tutorPath, search: `?${new URLSearchParams({ topic: relatedPrompt })}` }}>为此知识点生成讲义</Link>}
    <button className="secondary kg-back-to-map" type="button" onClick={() => document.getElementById("kg-course-map")?.scrollIntoView({ block: "start" })}>返回图谱</button>
  </aside>;
}

export function KnowledgeGraphPanels({ graph, nodeId, select, embedded = false }: {
  graph: Graph; nodeId: string | null; select: (id: string) => void; embedded?: boolean;
}) {
  const [kind, setKind] = useState<"all" | Relation["kind"]>("all");
  const selected = graph.nodes.find((node) => node.id === (nodeId ?? graph.focus_ids[0] ?? graph.root_id)) ?? graph.nodes[0];
  return <div className="kg-grid">
    <section className="card kg-graph-card" aria-label="专题关系图">
      <header className="kg-graph-header">
        <div><h2>{graph.title}</h2><p>{graph.nodes.length} 个知识点</p></div>
      </header>
      {graph.recommended_ids.length > 0 && <div className="kg-recommended"><strong>建议从这里开始</strong>
        {graph.nodes.filter((node) => graph.recommended_ids.includes(node.id)).map(({ id, name }) => (
          <button type="button" key={id} onClick={() => select(id)}>{name}</button>
        ))}</div>}
      <div className="kg-filter" role="group" aria-label="关系类型">
        <button type="button" aria-pressed={kind === "all"} onClick={() => setKind("all")}>全部关系</button>
        {Object.entries(relationNames).map(([id, name]) => {
          const relationKind = id as Relation["kind"];
          return <button key={id} type="button" data-kind={id} aria-pressed={kind === relationKind} onClick={() => setKind(relationKind)}>{name}</button>;
        })}
      </div>
      <KnowledgeGraphCanvas nodes={graph.nodes} relations={graph.relations} center={graphCenter(graph)}
        selected={selected.id} select={select} kind={kind} focus={graph.focus_ids} />
    </section>
    <ConceptDetail key={selected.id} graph={graph} selected={selected} select={select} embedded={embedded} />
  </div>;
}

export function KnowledgeGraphWorkspace({ onSessionExpired }: { onSessionExpired: () => void }) {
  const [params, setParams] = useSearchParams();
  const viewId = params.get("view");
  const nodeId = params.get("node");
  const [goal, setGoal] = useState("");
  const [result, setResult] = useState<SavedView | null>(null);
  const [loadError, setLoadError] = useState("");
  const [generateError, setGenerateError] = useState("");
  const [generating, setGenerating] = useState(false);
  const request = useRef<AbortController | null>(null);
  const previous = useRef<{ goal: string; id: string } | null>(null);
  const graph = result?.id === viewId ? result.graph : null;

  useEffect(() => {
    setLoadError("");
    if (!viewId) {
      setGoal("");
      setGenerateError("");
      return;
    }
    const controller = new AbortController();
    void demoRequest<SavedView>(`${api}/views/${encodeURIComponent(viewId)}`, "GET", undefined, controller.signal).then((view) => {
      if (controller.signal.aborted) return;
      setGoal(view.goal);
      setResult(view);
    }).catch((reason) => {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setLoadError(reason instanceof DemoApiError ? reason.message : "无法读取图谱，可以刷新页面重试。");
    });
    return () => controller.abort();
  }, [viewId, onSessionExpired]);

  useEffect(() => () => request.current?.abort(), []);

  function select(id: string) {
    const next = new URLSearchParams(params);
    next.set("node", id);
    setParams(next, { replace: true });
  }

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = goal.trim();
    if (request.current || text.length < 2) return;
    const controller = new AbortController();
    request.current = controller;
    setGenerating(true);
    setGenerateError("");
    const id = previous.current?.goal === text ? previous.current.id : crypto.randomUUID();
    previous.current = { goal: text, id };
    try {
      const view = await demoRequest<SavedView>(`${api}/views`, "POST", { goal: text, request_id: id }, controller.signal);
      if (controller.signal.aborted) return;
      previous.current = null;
      setResult(view);
      setParams({ view: view.id });
    } catch (reason) {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setGenerateError(reason instanceof DemoApiError ? reason.message : "生成未完成，学习目标已保留，可以重试。");
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setGenerating(false);
    }
  }

  return <main className="workspace kg-workspace">
    <WorkspaceHeader title="知识图谱智能体" tone="study" size="compact"
      actions={<>
        <KnowledgeGraphHistory active={viewId} disabled={generating} onSessionExpired={onSessionExpired} onDeleted={(id) => {
          if (id === viewId) {
            setResult(null);
            setParams({}, { replace: true });
          }
        }} onSelect={(id) => {
          if (id === viewId) return;
          setGenerateError("");
          setParams({ view: id });
        }} />
        {viewId && <button className="secondary" type="button" disabled={generating} onClick={() => setParams({})}>新建图谱</button>}
        <Link className="secondary workspace-hero-link" to="/agents">返回智能体工具</Link>
      </>} />
    <form className={`card kg-compose${viewId ? "" : " kg-compose-empty"}`} onSubmit={(event) => void generate(event)}>
      <PromptInput key={viewId ?? "new"} label="学习需求" scope="knowledge_graph" value={goal} rows={2} maxLength={600}
        disabled={generating} placeholder="输入想梳理的主题、学习目标或知识范围" onSessionExpired={onSessionExpired}
        onChange={(value) => { setGoal(value); setGenerateError(""); }} />
      <div className="kg-compose-actions">
        {generating && <p className="profile-muted" role="status">正在整理知识点和关系…</p>}
        <button className="primary" type="submit" disabled={generating || goal.trim().length < 2}>
          {generating ? "正在生成…" : "生成知识图谱"}
        </button>
      </div>
      {generateError && <p role="alert" className="error">{generateError}</p>}
    </form>
    {loadError && <p className="error" role="alert">{loadError}</p>}
    {viewId && !graph && !loadError && <p className="profile-muted" role="status">正在读取知识图谱…</p>}
    {graph && <KnowledgeGraphPanels key={viewId} graph={graph} nodeId={nodeId} select={select} />}
  </main>;
}
