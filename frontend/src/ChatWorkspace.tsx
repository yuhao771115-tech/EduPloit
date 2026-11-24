import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import Markdown from "react-markdown";
import { Link, useSearchParams } from "react-router";
import { assistantName, DemoApiError, demoRequest } from "./demoApi";
import { PracticePanel } from "./PracticePanel";

type Mode = "study" | "tutor";
type Attachment = { name: string; kind: string; truncated: boolean };
type Message = { role: "user" | "assistant"; content: string; attachments: Attachment[] };
type ThreadSummary = { id: string; title: string; updated_at: string };
type Thread = ThreadSummary & { messages: Message[] };
type Draft = { text: string; files: File[] };
type Attempt = { requestId: string; threadId: string | null };

const emptyDraft: Draft = { text: "", files: [] };
const allowedFiles = ".png,.jpg,.jpeg,.webp,.docx,.pdf,.pptx";
const examples = ["解释广度优先搜索，给一个简单示例。", "怎样从零开始复习数据结构？", "帮我区分容易混淆的两个知识点。"];
const dateFormat = new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric" });

export function ChatWorkspace({ mode, onSessionExpired }: { mode: Mode; onSessionExpired: () => void }) {
  const tutor = mode === "tutor";
  const title = tutor ? "课程辅导智能体" : "课程学习";
  const api = `/chat/${mode}/threads`;
  const [params, setParams] = useSearchParams();
  const activeId = params.get("id");
  const practice = !tutor && params.has("practice");
  const draftKey = activeId ?? "new";
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [thread, setThread] = useState<Thread | null>(null);
  const [listStatus, setListStatus] = useState("正在读取历史…");
  const [readError, setReadError] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const inFlight = useRef(false);
  const mounted = useRef(true);
  const active = useRef(activeId);
  const attempts = useRef<Record<string, Attempt>>({});
  const transcript = useRef<HTMLDivElement>(null);
  const draft = drafts[draftKey] ?? emptyDraft;
  const current = activeId === thread?.id ? thread : null;
  const messages = current?.messages;

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void demoRequest<ThreadSummary[]>(api, "GET", undefined, controller.signal).then((result) => {
      setThreads(result);
      setListStatus("");
    }).catch((reason) => {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setListStatus("读取历史失败，刷新可重试。");
    });
    return () => controller.abort();
  }, [api, onSessionExpired]);

  useEffect(() => {
    active.current = activeId;
    setReadError("");
    setError("");
    if (!activeId) return;
    const controller = new AbortController();
    void demoRequest<Thread>(`${api}/${encodeURIComponent(activeId)}`, "GET", undefined, controller.signal).then(setThread).catch((reason) => {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setReadError(reason instanceof DemoApiError ? reason.message : "无法读取这条对话，请重试。");
    });
    return () => controller.abort();
  }, [api, activeId, onSessionExpired]);

  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight;
  }, [messages, sending, practice]);

  function updateDraft(next: Draft) {
    const previous = attempts.current[draftKey];
    if (previous) attempts.current[draftKey] = { ...previous, requestId: crypto.randomUUID() };
    setDrafts((all) => ({ ...all, [draftKey]: next }));
    setError("");
  }

  function selectThread(id?: string) {
    if (inFlight.current) return;
    setParams(id ? { id } : {});
  }

  function togglePractice() {
    const next = new URLSearchParams(params);
    if (practice) next.delete("practice");
    else next.set("practice", "1");
    setParams(next);
  }

  function addFiles(files: FileList | null) {
    if (!files?.length) return;
    const combined = [...draft.files, ...Array.from(files)];
    if (combined.length > 4 || combined.some((file) => file.size > 8 * 1024 * 1024)) {
      setError("每条消息最多 4 个附件，每个不超过 8 MB。");
      return;
    }
    updateDraft({ ...draft, files: combined });
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current || (!draft.text.trim() && !draft.files.length) || (activeId && !current)) return;
    inFlight.current = true;
    setSending(true);
    setError("");
    try {
      const attempt = attempts.current[draftKey] ?? { requestId: crypto.randomUUID(), threadId: activeId };
      attempts.current[draftKey] = attempt;
      if (!attempt.threadId) attempt.threadId = (await demoRequest<Thread>(api, "POST")).id;
      const form = new FormData();
      form.append("message", draft.text);
      form.append("request_id", attempt.requestId);
      draft.files.forEach((file) => form.append("files", file));
      const updated = await demoRequest<Thread>(`${api}/${attempt.threadId}/turns`, "POST", form);
      if (!mounted.current) return;
      delete attempts.current[draftKey];
      setDrafts((all) => ({ ...all, [draftKey]: emptyDraft }));
      const summary = { id: updated.id, title: updated.title, updated_at: updated.updated_at };
      setThreads((history) => [summary, ...history.filter((item) => item.id !== updated.id)]);
      if (active.current === activeId) {
        setThread(updated);
        if (!activeId) setParams({ id: updated.id }, { replace: true });
      }
    } catch (reason) {
      if (!mounted.current) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError(reason instanceof DemoApiError ? reason.message : "发送失败，输入与附件已保留，可以重试。");
    } finally {
      inFlight.current = false;
      if (mounted.current) setSending(false);
    }
  }

  return (
    <main className="conversation-workspace" aria-label={title}>
      <aside className="conversation-history" aria-label="历史对话">
        <div className="history-header">
          <h2>历史对话</h2>
          <button className="secondary" type="button" disabled={sending} onClick={() => selectThread()}>＋ 新对话</button>
        </div>
        <div className="history-list">
          {listStatus && <p className="profile-muted" role="status">{listStatus}</p>}
          {!threads.length && !listStatus && <p className="profile-muted">开始对话后，记录会出现在这里。</p>}
          {threads.map((item) => (
            <button className="history-entry" type="button" key={item.id} aria-current={activeId === item.id ? "true" : undefined}
              disabled={sending} onClick={() => selectThread(item.id)} title={item.title}>
              <span>{item.title}</span><time dateTime={item.updated_at}>{dateFormat.format(new Date(item.updated_at))}</time>
            </button>
          ))}
        </div>
      </aside>
      <section className="conversation-main" aria-label={title}>
        <header className="conversation-header">
          <h1>{title}</h1>
          {tutor ? <Link className="inline-link" to="/agents">返回智能体工具</Link> : (
            <button className="secondary" type="button" disabled={sending} onClick={togglePractice}>
              {practice ? "返回对话" : "基础小测"}
            </button>
          )}
        </header>
        {practice ? <PracticePanel onSessionExpired={onSessionExpired} /> : (
          <>
            <div className="conversation-scroll" ref={transcript}>
              {readError && <p className="error" role="alert">{readError}</p>}
              {activeId && !current && !readError && <p className="profile-muted" role="status">正在读取对话…</p>}
              {!messages?.length && (!activeId || current) && (
                <div className="conversation-empty">
                  <span className="conversation-mark" aria-hidden="true">{tutor ? "课" : "学"}</span>
                  <h2>{tutor ? "需要讲解哪份课程资料？" : "今天想学什么？"}</h2>
                  <p>{tutor ? "上传课件、讲义或习题图片，也可以直接提问。" : "从一个概念、一道题或一项复习目标开始。"}</p>
                  {!tutor && <div className="conversation-examples">
                    {examples.map((example) => (
                      <button type="button" className="secondary" key={example} disabled={sending}
                        onClick={() => updateDraft({ ...draft, text: example })}>{example}</button>
                    ))}
                  </div>}
                </div>
              )}
              {messages?.map((message, index) => (
                <article key={index} className={`learning-message learning-${message.role}`}>
                  <span className="speaker">{message.role === "user" ? "你" : tutor ? "课程辅导智能体" : assistantName}</span>
                  {message.attachments.length > 0 && <ul className="attachment-list">
                    {message.attachments.map((file, fileIndex) => (
                      <li key={`${file.name}-${fileIndex}`} title={file.name}>{file.kind} · {file.name}{file.truncated && "（节选）"}</li>
                    ))}
                  </ul>}
                  {message.role === "user" ? <p className="question-text">{message.content}</p> : (
                    <div className="learning-markdown"><Markdown skipHtml disallowedElements={["img"]}>{message.content}</Markdown></div>
                  )}
                </article>
              ))}
              {sending && <p className="conversation-progress profile-muted" role="status">正在生成回复…</p>}
            </div>

            <form className="learning-composer" onSubmit={(event) => void send(event)}>
              {error && <p className="error" role="alert">{error}</p>}
              {draft.files.length > 0 && <ul className="attachment-list">
                {draft.files.map((file, index) => (
                  <li key={`${file.name}-${index}`}>
                    <span title={file.name}>{file.name}</span>
                    <button type="button" className="text-button" aria-label={`移除 ${file.name}`} disabled={sending}
                      onClick={() => updateDraft({ ...draft, files: draft.files.filter((_, itemIndex) => itemIndex !== index) })}>×</button>
                  </li>
                ))}
              </ul>}
              <textarea aria-label="你的学习问题" placeholder={tutor ? "输入问题或添加资料…" : "输入你想学习的问题…"}
                rows={2} maxLength={4000} value={draft.text} disabled={sending || Boolean(activeId && !current)}
                onChange={(event) => updateDraft({ ...draft, text: event.target.value })} />
              <div className="learning-composer-tools">
                {tutor && <label className="attachment-picker secondary">
                  <input type="file" multiple accept={allowedFiles} disabled={sending || Boolean(activeId && !current)}
                    onChange={(event) => { addFiles(event.target.files); event.target.value = ""; }} />
                  <span>＋ 添加资料</span>
                </label>}
                {tutor && <span className="profile-muted upload-formats">图片、PDF、DOCX、PPTX</span>}
                <button className="primary" type="submit" disabled={sending || Boolean(activeId && !current) || (!draft.text.trim() && !draft.files.length)}>
                  {sending ? "发送中…" : "发送"}
                </button>
              </div>
            </form>
          </>
        )}
      </section>
    </main>
  );
}
