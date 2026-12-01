import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import { HistoryDeleteButton, useHistoryDeletion } from "./HistoryDelete";
import { isComplete, OutlineEditor } from "./PresentationOutlineEditor";
import { PresentationPreview } from "./PresentationPreview";
import { PresentationTemplatePicker } from "./PresentationTemplatePicker";
import { PromptInput } from "./PromptInput";
import { WorkspaceHeader } from "./WorkspaceHeader";
import type { Conversation, Deck, Outline, Template, TemplateOption, TextDraft, Workspace } from "./presentationTypes";

const api = "/presentation";
const threadsApi = api + "/threads";
const examples = ["做一份面向大一学生的 7 页广度优先搜索课件。", "做一份深蓝底、适合软件项目答辩的 8 页 PPT。"];
const dateFormat = new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const originLabel = { generated: "生成", manual: "手动修改", ai: "AI 修改" };

type Task = "history" | "planning" | "revising" | "generating" | "saving" | "designing";
type ErrorArea = "history" | "chat" | "result";
type MessageReply = { workspace: Workspace; open_outline: boolean; template_hint?: Template | null };

export function PresentationWorkspace({ active, onSessionExpired }: { active: boolean; onSessionExpired: () => void }) {
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [message, setMessage] = useState("");
  const [outline, setOutline] = useState<Outline | null>(null);
  const [templates, setTemplates] = useState<TemplateOption[]>([]);
  const [templateId, setTemplateId] = useState("");
  const [templateHint, setTemplateHint] = useState<Template | null>(null);
  const [archivedDeck, setArchivedDeck] = useState<Deck | null>(null);
  const [showPreview, setShowPreview] = useState(false);
  const [slideIndex, setSlideIndex] = useState(0);
  const [editing, setEditing] = useState<TextDraft | null>(null);
  const [busy, setBusy] = useState<Task | null>(null);
  const [error, setError] = useState<{ area: ErrorArea; text: string } | null>(null);
  const deletion = useHistoryDeletion(onSessionExpired);
  const inFlight = useRef(false);
  const initialized = useRef(false);
  const transcript = useRef<HTMLDivElement>(null);
  const deck = archivedDeck ?? workspace?.deck;
  const canRevise = showPreview && !!deck && !archivedDeck;
  const locked = !!busy || !!editing || deletion.deleting;
  const draftChanged = JSON.stringify(outline) !== JSON.stringify(workspace?.outline ?? null);
  const validDraft = !!outline && isComplete(outline);
  const messages = workspace?.messages;
  const latestVersion = workspace?.latest_version;
  const talking = busy === "planning" || busy === "revising";
  const selectedTemplate = templates.find((item) => item.slug === templateId);

  useEffect(() => {
    if (active && !initialized.current) {
      initialized.current = true;
      void loadHistory(true);
    }
  }, [active]);

  useEffect(() => {
    if (active && transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight;
  }, [active, messages, talking]);

  async function run(task: Task, area: ErrorArea, action: () => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(task);
    setError(null);
    try {
      await action();
    } catch (reason) {
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError({ area, text: reason instanceof DemoApiError ? reason.message : "请求失败，请稍后重试。" });
    } finally {
      inFlight.current = false;
      setBusy(null);
    }
  }

  function accept(next: Workspace) {
    setWorkspace(next);
    setOutline(next.outline);
    setArchivedDeck(null);
    setConversations((history) => [
      { id: next.id, title: next.title, updated_at: next.updated_at, latest_version: next.latest_version },
      ...history.filter(({ id }) => id !== next.id),
    ].sort((a, b) => b.updated_at.localeCompare(a.updated_at)));
  }

  function openWorkspace(next: Workspace) {
    accept(next);
    setShowPreview(!!next.deck && !next.draft_changed);
    setSlideIndex(0);
    setMessage("");
    setEditing(null);
    setTemplateId("");
    setTemplateHint(null);
  }

  async function loadHistory(resume = false) {
    await run("history", "history", async () => {
      const [found, catalog] = await Promise.all([
        demoRequest<Conversation[]>(threadsApi),
        demoRequest<TemplateOption[]>(api + "/templates"),
      ]);
      setTemplates(catalog);
      setConversations(found);
      if (resume && found[0]) openWorkspace(await demoRequest<Workspace>(`${threadsApi}/${found[0].id}`));
    });
  }

  function resetConversation() {
    setWorkspace(null);
    setArchivedDeck(null);
    setOutline(null);
    setTemplateId("");
    setTemplateHint(null);
    setSlideIndex(0);
    setMessage("");
    setShowPreview(false);
    setError(null);
  }

  function newConversation() {
    if (locked) return;
    resetConversation();
    setHistoryOpen(false);
  }

  function deleteConversation(id: string) {
    void deletion.remove(`${threadsApi}/${id}`, () => {
      setConversations((history) => history.filter((item) => item.id !== id));
      if (workspace?.id === id) resetConversation();
    });
  }

  function selectConversation(id: string) {
    if (locked) return;
    void run("history", "history", async () => {
      openWorkspace(await demoRequest<Workspace>(`${threadsApi}/${id}`));
      setHistoryOpen(false);
    });
  }

  function selectVersion(version: number) {
    if (locked || !workspace) return;
    const found = workspace.versions.find((item) => item.version === version);
    if (!found) return;
    if (version === latestVersion) {
      setArchivedDeck(null);
      setShowPreview(true);
      setSlideIndex(0);
      setError(null);
      return;
    }
    void run("history", "result", async () => {
      setArchivedDeck(await demoRequest<Deck>(`${api}/decks/${found.id}`));
      setShowPreview(true);
      setSlideIndex(0);
    });
  }

  function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = message.trim();
    if (!text || locked || archivedDeck) return;
    if (!canRevise && outline && !validDraft) {
      setError({ area: "chat", text: "请先补全大纲中的空白标题，或撤销这次编辑。" });
      return;
    }
    void run(canRevise ? "revising" : "planning", "chat", async () => {
      const current = workspace ?? await demoRequest<Workspace>(threadsApi, "POST");
      if (!workspace) accept(current);
      const reply = await demoRequest<MessageReply>(`${threadsApi}/${current.id}/messages`, "POST", {
        revision: current.revision, message: text, mode: canRevise ? "revise" : "outline",
        ...(canRevise ? { page: slideIndex + 1 } : { outline }),
      });
      accept(reply.workspace);
      if (!canRevise) setTemplateHint(reply.template_hint ?? null);
      if (canRevise && reply.workspace.deck?.template?.slug !== current.deck?.template?.slug) {
        setTemplateId(reply.workspace.deck?.template?.slug ?? "");
      }
      if (reply.open_outline) setShowPreview(false);
      setMessage("");
    });
  }

  function saveOutline() {
    if (!workspace || !outline || !validDraft || locked) return;
    void run("saving", "result", async () => {
      accept(await demoRequest<Workspace>(`${threadsApi}/${workspace.id}/outline`, "PUT", { revision: workspace.revision, outline }));
    });
  }

  function generate() {
    if (!workspace || !outline || !validDraft || !selectedTemplate || locked) return;
    void run("generating", "result", async () => {
      const updated = await demoRequest<Workspace>(`${threadsApi}/${workspace.id}/decks`, "POST", {
        revision: workspace.revision, confirmed_outline: outline, template_id: selectedTemplate.slug,
      });
      accept(updated);
      setShowPreview(true);
      setSlideIndex(0);
    });
  }

  function applyNewDesign() {
    if (!workspace || locked || archivedDeck || deck?.design_version !== 1) return;
    void run("designing", "result", async () => {
      accept(await demoRequest<Workspace>(`${threadsApi}/${workspace.id}/design`, "POST", { revision: workspace.revision }));
    });
  }

  function changeTemplate(value: string) {
    if (value && workspace && !archivedDeck && !locked) {
      void run("designing", "result", async () => {
        accept(await demoRequest<Workspace>(`${threadsApi}/${workspace.id}/design`, "POST", {
          revision: workspace.revision, template_id: value,
        }));
        setTemplateId(value);
      });
    }
  }

  async function saveText() {
    if (!workspace || !editing || archivedDeck) return;
    await run("saving", "result", async () => {
      accept(await demoRequest<Workspace>(`${threadsApi}/${workspace.id}/text`, "PUT", {
        revision: workspace.revision, field: editing.field.key, value: editing.value.trim(),
      }));
      setEditing(null);
    });
  }

  return (
    <main className="workspace presentation-workspace">
      <WorkspaceHeader title="PPT生成智能体" tone="create" size="compact"
        description="从主题与听众出发，编辑大纲、选择模板并预览成稿。"
        actions={<div className="presentation-tools">
          <button className="secondary" type="button" disabled={locked} onClick={newConversation}>＋ 新对话</button>
          <button className="secondary" type="button" disabled={locked} aria-expanded={historyOpen} aria-controls="ppt-history"
            onClick={() => {
              setHistoryOpen(!historyOpen);
              if (!historyOpen) void loadHistory();
            }}>历史记录</button>
          <Link className="secondary workspace-hero-link" to="/agents">返回智能体工具</Link>
          {historyOpen && <aside className="card presentation-history" id="ppt-history" aria-label="PPT 历史记录">
            {error?.area === "history" && <p className="error" role="alert">{error.text}</p>}
            {deletion.error && <p className="error" role="alert">{deletion.error}</p>}
            {!conversations.length && <p className="profile-muted">{busy === "history" ? "正在读取…" : "开始对话后，记录会出现在这里。"}</p>}
            {conversations.map((item) => (
              <div key={item.id} className="history-row">
                <button className="history-entry" type="button" disabled={locked}
                  aria-current={item.id === workspace?.id ? "true" : undefined} onClick={() => selectConversation(item.id)} title={item.title}>
                  <span>{item.title}</span>
                  <time dateTime={item.updated_at}>{dateFormat.format(new Date(item.updated_at))}</time>
                  <small>{item.latest_version ? `已生成 · 版本 ${item.latest_version}` : "大纲草稿"}</small>
                </button>
                <HistoryDeleteButton title={item.title} disabled={locked} onDelete={() => deleteConversation(item.id)}
                  confirmation={`删除「${item.title}」的 PPT 对话及其中的全部版本？`} />
              </div>
            ))}
          </aside>}
        </div>} />
      <div className="presentation-layout">
        <section className="card presentation-chat" aria-labelledby="presentation-chat-title">
          <h2 id="presentation-chat-title">需求对话</h2>
          <div className="presentation-transcript presentation-scroll" ref={transcript} role="region" aria-label="对话记录" tabIndex={0}>
            {error?.area === "history" && !historyOpen && <p className="error" role="alert">{error.text}</p>}
            {!messages?.length && <div className="presentation-empty">
              <p>告诉我主题、听众和预计页数，我会先拟一份大纲。</p>
              {examples.map((example) => <button type="button" className="secondary" key={example} disabled={locked}
                onClick={() => setMessage(example)}>{example}</button>)}
            </div>}
            {messages?.map(({ role, content, version }, index) => (
              <article className={`message ${role}-message`} key={index}>
                <p className="speaker">{role === "user" ? "你" : "PPT生成智能体"}</p>
                <p>{content}</p>
                {version !== null && <button className="text-button" type="button" disabled={locked}
                  onClick={() => selectVersion(version)}>查看版本 {version}</button>}
              </article>
            ))}
            {talking && <p className="profile-muted" role="status">{canRevise ? "正在修改当前成稿…" : "正在安排大纲…"}</p>}
          </div>
          <form className="presentation-composer" onSubmit={send}>
            {error?.area === "chat" && <p className="error" role="alert">{error.text}</p>}
            <PromptInput key={workspace?.id} label="演示文稿需求或修改意见" rows={3} value={message} maxLength={2000} disabled={locked || !!archivedDeck}
              placeholder={archivedDeck ? "返回最新版即可继续对话" : canRevise ? "例如：精简第 3 页的要点，或换成科技风…" : "输入主题、汇报场合和想要的风格…"}
              scope={canRevise ? "presentation_revision" : "presentation"}
              context={canRevise ? `用户正在预览《${deck.title}》第 ${slideIndex + 1} 页，仅在用户提到当前页时使用页码。` : ""}
              onChange={setMessage} onSessionExpired={onSessionExpired} />
            {outline && !archivedDeck && <details className="ppt-chart-help">
              <summary>如何添加图表数据</summary>
              <p>按成稿页码发送数据，例如「第 3 页图表：第 1 周=12，第 2 周=18，第 3 周=24」。</p>
            </details>}
            <button className="primary" type="submit" disabled={locked || !!archivedDeck || !message.trim()}>
              {canRevise ? "发送修改要求" : "发送"}
            </button>
          </form>
        </section>

        <section className="card presentation-result" aria-labelledby="presentation-result-title">
          <div>
            <div className="presentation-result-header">
              <h2 id="presentation-result-title">{showPreview ? "演示文稿预览" : "编辑大纲"}</h2>
              {workspace?.deck && <div className="presentation-result-actions">
                {showPreview && !archivedDeck && deck?.design_version === 1 && (
                  <button className="secondary" type="button" disabled={locked} onClick={applyNewDesign}>
                    {busy === "designing" ? "正在应用…" : "应用新版式"}
                  </button>
                )}
                {showPreview && <select aria-label="成稿版本" value={deck?.version} disabled={locked}
                  onChange={(event) => selectVersion(Number(event.target.value))}>
                  {workspace.versions.map((item) => <option key={item.id} value={item.version}>
                    {item.version === latestVersion ? `最新版 ${item.version}` : `版本 ${item.version}`} · {originLabel[item.origin]}
                  </option>)}
                </select>}
                <button className="secondary" type="button" disabled={locked || (!showPreview && draftChanged)} onClick={() => {
                  setShowPreview(!showPreview);
                  setArchivedDeck(null);
                  setSlideIndex(0);
                  setError(null);
                }}>{showPreview ? "编辑大纲" : "查看成稿"}</button>
              </div>}
            </div>
            {!!templates.length && showPreview && deck && <div className="ppt-style-control">
              {archivedDeck ? <span>风格 · {archivedDeck.template?.name ?? "原版式"}</span> : <label>
                <span>PPT 风格</span>
                <select aria-label="PPT 风格" value={deck.template?.slug ?? ""}
                  disabled={locked} onChange={(event) => changeTemplate(event.target.value)}>
                  <option value="" disabled>原版式</option>
                  {templates.map((item) => <option key={item.slug} value={item.slug}>{item.name}</option>)}
                </select>
              </label>}
              {!archivedDeck && deck.template && <span className="profile-muted">{deck.template.tagline}</span>}
            </div>}
          </div>
          <div className="presentation-scroll" key={showPreview ? "preview" : "outline"} role="region"
            aria-label={showPreview ? "演示文稿内容" : "大纲内容"} tabIndex={0}>
            {showPreview && deck ? (
              <PresentationPreview deck={deck} index={Math.min(slideIndex, deck.slides.length - 1)} setIndex={setSlideIndex}
                editable={!archivedDeck} editing={editing} setEditing={setEditing} busy={!!busy} onSave={saveText} />
            ) : outline ? (
              <div className="ppt-outline-draft">
                <PresentationTemplatePicker templates={templates} selected={templateId} recommended={templateHint?.slug}
                  title={outline.title} disabled={locked} onSelect={setTemplateId} />
                <OutlineEditor outline={outline} busy={!!busy} update={setOutline} />
              </div>
            ) : <p className="profile-muted">发送需求后，目录和各部分的大标题、小标题会显示在这里。</p>}
          </div>
          {((!showPreview && outline) || error?.area === "result" || archivedDeck) && <div className="presentation-result-footer">
            {error?.area === "result" && <p className="error" role="alert">{error.text}</p>}
            {archivedDeck && latestVersion != null && <p className="profile-muted presentation-archived-note">正在查看历史版本。<button
              type="button" className="text-button" disabled={locked} onClick={() => selectVersion(latestVersion)}>返回最新版</button></p>}
            {!showPreview && outline && <div className="outline-confirm">
              <div className="ppt-outline-status">
                <span className="profile-muted">{outline.sections.reduce((count, section) => count + section.topics.length, 2)} 页，含封面和目录</span>
                <span role="status">{selectedTemplate ? "已选" + selectedTemplate.name : "请先选择风格"}</span>
              </div>
              {draftChanged && <div className="presentation-result-actions">
                <button type="button" className="text-button" disabled={locked} onClick={() => setOutline(workspace?.outline ?? null)}>撤销编辑</button>
                <button type="button" className="secondary" disabled={locked || !validDraft} onClick={saveOutline}>保存大纲</button>
              </div>}
              <button type="button" className="primary" disabled={locked || !validDraft || !selectedTemplate} onClick={generate}>
                {busy === "generating" ? "正在生成 PPT…" : "确认大纲并生成 PPT"}
              </button>
            </div>}
          </div>}
        </section>
      </div>
    </main>
  );
}
