import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";
import { useAgentResource } from "./customAgents";
import { DemoApiError, demoRequest } from "./demoApi";
import { diagramBlob, diagramPng, downloadDiagram, renderDiagram } from "./diagramRender";
import type { RenderedDiagram } from "./diagramRender";
import { DiagramStructure } from "./DiagramStructure";
import { HistoryDeleteButton } from "./HistoryDelete";
import { diagramApi, diagramTypes, exampleDiagram } from "./diagrams";
import type { Diagram, DiagramDocument, DiagramDraft, DiagramKind, DiagramSummary } from "./diagrams";
import { WorkspaceHeader } from "./WorkspaceHeader";
import "./diagramWorkspace.css";

const kinds = Object.keys(diagramTypes) as DiagramKind[];
const documentsApi = diagramApi + "/documents";

export function DiagramWorkspace({ onSessionExpired }: { onSessionExpired: () => void }) {
  const [kind, setKind] = useState<DiagramKind | "auto">("auto");
  const [description, setDescription] = useState("");
  const [graph, setGraph] = useState<Diagram | null>(null);
  const [reason, setReason] = useState("");
  const [questions, setQuestions] = useState<string[]>([]);
  const [issues, setIssues] = useState<string[]>([]);
  const [code, setCode] = useState("");
  const [graphDirty, setGraphDirty] = useState(false);
  const [preview, setPreview] = useState<{ code: string; image: RenderedDiagram } | null>(null);
  const [tab, setTab] = useState<"preview" | "code">("preview");
  const [record, setRecord] = useState<{ id: string; revision: number | null }>(() => ({ id: crypto.randomUUID(), revision: null }));
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [renderError, setRenderError] = useState("");
  const [notice, setNotice] = useState("");
  const operation = useRef<AbortController | null>(null);
  const history = useRef<HTMLDialogElement>(null);
  const output = useRef<HTMLElement>(null);
  const records = useAgentResource<DiagramSummary[]>(documentsApi, onSessionExpired);

  useEffect(() => () => operation.current?.abort(), []);

  async function run(status: string, action: (signal: AbortSignal) => Promise<void>) {
    if (operation.current) return;
    const request = new AbortController();
    operation.current = request;
    setBusy(status);
    setError("");
    setNotice("");
    try {
      await action(request.signal);
    } catch (failure) {
      if (request.signal.aborted) return;
      if (failure instanceof DemoApiError && failure.status === 401) onSessionExpired();
      else setError(failure instanceof Error ? failure.message.slice(0, 420) : "操作失败，请重试。");
    } finally {
      operation.current = null;
      if (!request.signal.aborted) setBusy("");
    }
  }

  function openGraph(draft: Diagram, recommendedReason = "", missing: string[] = []) {
    setGraph(draft);
    setKind(draft.kind);
    setReason(recommendedReason);
    setQuestions(missing);
    setIssues([]);
    setCode("");
    setPreview(null);
    setGraphDirty(true);
    setTab("preview");
    setRecord({ id: crypto.randomUUID(), revision: null });
    setError("");
    setRenderError("");
    setNotice("");
  }

  function scrollToOutput() {
    if (window.matchMedia("(max-width: 870px)").matches) {
      requestAnimationFrame(() => output.current?.scrollIntoView({ block: "start" }));
    }
  }

  async function render(source: string, currentKind: DiagramKind, signal: AbortSignal) {
    setRenderError("");
    try {
      const image = await renderDiagram(source, currentKind);
      if (signal.aborted) return;
      setPreview({ code: source, image });
      setTab("preview");
      scrollToOutput();
    } catch (failure) {
      if (signal.aborted) return;
      setTab("code");
      setRenderError(failure instanceof Error ? failure.message.slice(0, 420) : "渲染失败，请检查 Mermaid 语法。");
      scrollToOutput();
    }
  }

  async function compile(draft: Diagram, signal: AbortSignal) {
    const response = await demoRequest<{ code: string | null; issues: string[] }>(diagramApi + "/compile", "POST", draft, signal);
    if (signal.aborted) return;
    setIssues(response.issues);
    if (!response.code) return;
    setCode(response.code);
    setGraphDirty(false);
    await render(response.code, draft.kind, signal);
  }

  function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void run("正在分析需求…", async (signal) => {
      const draft = await demoRequest<DiagramDraft>(diagramApi + "/draft", "POST", {
        description: description.trim(), kind: kind === "auto" ? null : kind,
      }, signal);
      if (!signal.aborted) openGraph(draft.graph, draft.reason, draft.questions);
    });
  }

  function loadExample() {
    if (kind === "auto") return;
    const draft = exampleDiagram(kind);
    openGraph(draft);
    setDescription("图书借阅系统示例");
    void run("正在渲染示例…", (signal) => compile(draft, signal));
  }

  function loadDocument(id: string) {
    void run("正在打开图稿…", async (signal) => {
      const saved = await demoRequest<DiagramDocument>(`${documentsApi}/${id}`, "GET", undefined, signal);
      if (signal.aborted) return;
      history.current?.close();
      openGraph(saved.graph);
      setRecord({ id, revision: saved.revision });
      setDescription(saved.description);
      setCode(saved.code);
      setGraphDirty(false);
      await render(saved.code, saved.graph.kind, signal);
    });
  }

  function deleteDocument(id: string) {
    void run("正在删除图稿…", async (signal) => {
      await demoRequest<void>(`${documentsApi}/${id}`, "DELETE", undefined, signal);
      if (signal.aborted) return;
      records.setResource((items) => items?.filter((item) => item.id !== id) ?? null);
      if (record.id === id) {
        setKind("auto");
        setDescription("");
        setGraph(null);
        setPreview(null);
        setCode("");
        setQuestions([]);
        setIssues([]);
        setReason("");
        setRenderError("");
        setRecord({ id: crypto.randomUUID(), revision: null });
      }
    });
  }

  const exactPreview = !graphDirty && preview?.code === code.trim() ? preview.image : null;

  function save() {
    if (!graph || !exactPreview) return;
    void run("正在保存图稿…", async (signal) => {
      const saved = await demoRequest<DiagramDocument>(`${documentsApi}/${record.id}`, "PUT",
        { graph, code: code.trim(), description, revision: record.revision }, signal);
      if (signal.aborted) return;
      setRecord({ id: saved.id, revision: saved.revision });
      setNotice("已保存到绘图记录。");
      records.retry();
    });
  }

  function renderEditedCode() {
    if (!graph) return;
    void run("正在渲染源码…", async (signal) => {
      await render(code.trim(), graph.kind, signal);
      if (!signal.aborted) {
        setGraphDirty(false);
        setIssues([]);
      }
    });
  }

  const config = kind === "auto" ? null : diagramTypes[kind];
  return <main className="workspace diagram-workspace">
    <WorkspaceHeader title="计算机绘图智能体" size="compact" tone="study"
      description="为课程设计、实验报告和项目答辩绘制可编辑的技术图。"
      actions={<>
        <button className="secondary" type="button" aria-haspopup="dialog" disabled={!!busy} onClick={() => history.current?.showModal()}>绘图记录</button>
        <Link className="secondary workspace-hero-link" to="/agents">返回智能体工具</Link>
      </>} />
    <section className="diagram-kinds" aria-label="图类型">
      <button type="button" data-kind="auto" aria-pressed={kind === "auto"} disabled={!!busy} onClick={() => setKind("auto")}>
        <strong>自动选图</strong><small>按汇报目的推荐</small>
      </button>
      {kinds.map((type) => <button key={type} type="button" data-kind={type} aria-pressed={kind === type}
        disabled={!!busy} onClick={() => setKind(type)}>
        <strong>{diagramTypes[type].name}</strong><small>{diagramTypes[type].use}</small>
      </button>)}
    </section>

    {busy && <p className="diagram-feedback profile-muted" role="status">{busy}</p>}
    {error && <p className="diagram-feedback error" role="alert">{error}</p>}
    <div className="diagram-layout">
      <section className="card diagram-input" aria-labelledby="diagram-input-title">
        <h2 id="diagram-input-title">绘图需求</h2>
        <form onSubmit={generate}>
          <label className="input-group">作业描述或汇报目的
            <textarea rows={4} maxLength={5000} value={description} disabled={!!busy}
              placeholder="例如，我想讲清楚用户提交代码后，前端、判题服务和数据库怎样协作。"
              onChange={(event) => setDescription(event.target.value)} />
          </label>
          <p className="profile-muted diagram-guide">{config?.guide ?? "描述想讲清楚的问题，智能体会推荐合适的图类型。"}</p>
          <div className="actions diagram-actions">
            <button type="submit" className="primary" disabled={!!busy || !description.trim()}>生成图结构</button>
            {kind !== "auto" && <>
              <button className="secondary" type="button" disabled={!!busy} onClick={loadExample}>载入示例</button>
              <button className="text-button" type="button" disabled={!!busy} onClick={() =>
                openGraph({ kind, title: "", level: "level1", nodes: [], edges: [] })}>从空白开始</button>
            </>}
          </div>
        </form>
        {graph && <section className="diagram-edit" aria-labelledby="diagram-structure-title">
          <div className="diagram-field-heading">
            <h2 id="diagram-structure-title">校对图结构</h2>
            <span className="diagram-kind-label">{diagramTypes[graph.kind].name}</span>
          </div>
          {reason && <p className="diagram-guide">{reason}</p>}
          {questions.length > 0 && <div className="diagram-questions">
            <strong>待确认的信息</strong>
            <ul>{questions.map((question, index) => <li key={index}>{question}</li>)}</ul>
            <button className="text-button" type="button" onClick={() => setQuestions([])}>已核对</button>
          </div>}
          <DiagramStructure graph={graph} busy={!!busy} onChange={(draft) => {
            setGraph(draft);
            setGraphDirty(true);
            setIssues([]);
          }} onCompile={() => void run("正在检查并渲染…", (signal) => compile(graph, signal))} />
          {issues.length > 0 && <ul className="error diagram-issues" role="alert">
            {issues.map((issue, index) => <li key={index}>{issue}</li>)}
          </ul>}
        </section>}
      </section>

      <section ref={output} className="card diagram-output" aria-labelledby="diagram-output-title">
        <header className="diagram-output-heading">
          <h2 id="diagram-output-title">图稿</h2>
          <div className="diagram-output-switch" role="group" aria-label="查看方式">
            <button type="button" aria-pressed={tab === "preview"} onClick={() => setTab("preview")}>图形预览</button>
            <button type="button" aria-pressed={tab === "code"} disabled={!code} onClick={() => setTab("code")}>Mermaid 源码</button>
          </div>
        </header>
        {tab === "preview" ? <figure className="diagram-canvas">
          {preview ? <>
            <figcaption>{graph?.title || "绘图预览"}</figcaption>
            <DiagramImage diagram={preview.image} title={graph?.title || "绘图预览"} />
          </> : <p>生成图结构并确认后，图形会显示在这里。</p>}
        </figure> : <div className="diagram-code">
          <label className="input-group">Mermaid 源码
            <textarea rows={17} maxLength={24000} spellCheck={false} value={code} disabled={!!busy}
              onChange={(event) => { setCode(event.target.value); setRenderError(""); }} />
          </label>
          <div className="actions diagram-actions">
            <button className="primary" type="button" disabled={!!busy || !code.trim()} onClick={renderEditedCode}>渲染源码</button>
            <button className="secondary" type="button" disabled={!!busy || !code.trim()} onClick={() => void run("正在复制源码…",
              async () => { await navigator.clipboard.writeText(code); setNotice("源码已复制。"); })}>复制源码</button>
          </div>
        </div>}
        {renderError && <p className="error diagram-render-error" role="alert">{renderError}</p>}
        {preview && !exactPreview && <p className="profile-muted diagram-stale" role="status">
          {graphDirty ? "图结构已修改，请重新生成图形。" : "源码已修改，请重新渲染。"}
        </p>}
        {exactPreview && graph && <div className="actions diagram-output-actions">
          <button type="button" className="secondary" disabled={!!busy}
            onClick={() => downloadDiagram(diagramBlob(exactPreview.svg), graph.title, "svg")}>下载 SVG</button>
          <button type="button" className="secondary" disabled={!!busy} onClick={() => void run("正在导出 PNG…",
            async () => downloadDiagram(await diagramPng(exactPreview), graph.title, "png"))}>下载 PNG</button>
          <button type="button" className="secondary" disabled={!!busy}
            onClick={() => downloadDiagram(new Blob([code], { type: "text/plain;charset=utf-8" }), graph.title, "mmd")}>下载源码</button>
          <button type="button" className="primary" disabled={!!busy} onClick={save}>保存图稿</button>
        </div>}
        {notice && <p className="diagram-feedback diagram-stale" role="status">{notice}</p>}
      </section>
    </div>

    <dialog ref={history} className="diagram-history" aria-labelledby="diagram-history-title"
      onClick={(event) => { if (event.target === event.currentTarget) history.current?.close(); }}>
      <section>
        <header className="diagram-output-heading">
          <h2 id="diagram-history-title">绘图记录</h2>
          <button type="button" className="secondary" onClick={() => history.current?.close()}>关闭</button>
        </header>
        {records.error && <p className="error" role="alert">{records.error} <button type="button" className="text-button" onClick={records.retry}>重试</button></p>}
        {!records.resource && !records.error && <p role="status">正在读取…</p>}
        {records.resource?.length === 0 && <p>暂无已保存的图稿。</p>}
        {busy && <p role="status">{busy}</p>}
        {error && <p className="error" role="alert">{error}</p>}
        <ul>
          {records.resource?.map((entry) => <li className="history-row" key={entry.id}>
            <button type="button" className="history-entry" disabled={!!busy} onClick={() => loadDocument(entry.id)}>
              <strong>{entry.title}</strong><small>{diagramTypes[entry.kind].name} · {new Date(entry.updated_at).toLocaleDateString("zh-CN")}</small>
            </button>
            <HistoryDeleteButton title={entry.title} disabled={!!busy} onDelete={() => deleteDocument(entry.id)} />
          </li>)}
        </ul>
      </section>
    </dialog>
  </main>;
}

function DiagramImage({ diagram, title }: { diagram: RenderedDiagram; title: string }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const next = URL.createObjectURL(diagramBlob(diagram.svg));
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [diagram]);
  return url ? <img src={url} alt={title} width={diagram.width} height={diagram.height} /> : null;
}
