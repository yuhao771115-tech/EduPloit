import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import Markdown from "react-markdown";
import { Link, useSearchParams } from "react-router";
import { CourseResources } from "./CourseResources";
import type { CourseBundleReference } from "./CourseResources";
import { assistantName, DemoApiError, demoRequest } from "./demoApi";
import { EnglishAudioRecorder } from "./EnglishAudioRecorder";
import { HistoryDeleteButton, useHistoryDeletion } from "./HistoryDelete";
import { ProfileSuggestion } from "./ProfileSuggestion";
import type { Suggestion } from "./ProfileSuggestion";
import { PromptInput } from "./PromptInput";
import { TutorHandoutDialog } from "./TutorHandout";
import type { Handout } from "./TutorHandout";
import { WorkspaceHeader } from "./WorkspaceHeader";
import { agentPath } from "./customAgents";
import { useStudyActivity } from "./studyActivity";
import type { ResourceKind } from "./studyActivity";

type Mode = "study" | "tutor" | "english";
type ChatProps = { onSessionExpired: () => void } & (
  { mode: Mode } | { mode: "custom"; agent: { id: string; name: string; greeting: string } }
);
type Attachment = { name: string; kind: string; truncated: boolean; transcript?: string | null };
type Message = {
  role: "user" | "assistant";
  content: string;
  attachments: Attachment[];
  handout?: Handout | null;
  request_id?: string | null;
  resources?: CourseBundleReference | null;
  profile_suggestion?: Suggestion | null;
  profile_updated?: boolean;
};
type ThreadSummary = { id: string; title: string; updated_at: string };
type Thread = ThreadSummary & { messages: Message[] };
type Draft = { text: string; files: File[] };
type Output = "reply" | "handout";
type Attempt = { requestId: string; threadId: string | null; output: Output };

const emptyDraft: Draft = { text: "", files: [] };
const allowedFiles = ".png,.jpg,.jpeg,.webp,.docx,.pdf,.pptx";
const imageFiles = ".png,.jpg,.jpeg,.webp";
const audioFiles = ".wav,.mp3,.webm,.ogg,.opus,.flac";
const examples = ["我想学习数据结构", "带我学习二叉树遍历", "讲解队列和栈的区别"];
const englishExamples = ["Let's talk about my weekend.", "Can we practice ordering coffee?", "Help me improve my English writing."];
const dateFormat = new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric" });

function isAudio(file: File) {
  return /\.(wav|mp3|webm|ogg|opus|flac)$/i.test(file.name);
}

function MessageAttachments({ attachments }: { attachments: Attachment[] }) {
  if (!attachments.length) return null;
  const regular = attachments.filter((file) => file.transcript == null);
  const recognized = attachments.filter((file) => file.transcript != null);
  return <>
    {regular.length > 0 && <ul className="attachment-list">{regular.map((file, index) => (
      <li key={index} title={file.name}>{file.kind} · {file.name}{file.truncated && "（节选）"}</li>
    ))}</ul>}
    {recognized.length > 0 && <ul className="recognized-attachments">{recognized.map((file, index) => (
      <li key={index}>
        <p><strong>{file.kind === "英语语音" ? "语音转写" : "手写识别"}</strong> <span>{file.name}{file.truncated && "（节选）"}</span></p>
        {file.transcript ? <p className="recognized-transcript" lang="en">{file.transcript}</p> : <p>未识别出清晰的手写英文。</p>}
      </li>
    ))}</ul>}
  </>;
}

export function ChatWorkspace(props: ChatProps) {
  const { mode, onSessionExpired } = props;
  const custom = props.mode === "custom" ? props.agent : undefined;
  const tutor = mode === "tutor";
  const english = mode === "english";
  const title = custom?.name ?? (english ? "英语练习智能体" : tutor ? "课程辅导智能体" : "多模态资源学习");
  const api = `/chat/${mode}/threads`;
  const scopeQuery = custom ? `?agent_id=${encodeURIComponent(custom.id)}` : "";
  const [params, setParams] = useSearchParams();
  const activeId = params.get("id");
  const draftKey = activeId ?? "new";
  const [drafts, setDrafts] = useState<Record<string, Draft>>((): Record<string, Draft> => {
    const topic = tutor && !activeId ? params.get("topic")?.trim().slice(0, 4000) : undefined;
    return topic ? { new: { text: topic, files: [] } } : {};
  });
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [thread, setThread] = useState<Thread | null>(null);
  const [listStatus, setListStatus] = useState("正在读取历史…");
  const [readError, setReadError] = useState("");
  const [error, setError] = useState("");
  const [pendingOutput, setPendingOutput] = useState<Output | null>(null);
  const [openHandout, setOpenHandout] = useState<Handout | null>(null);
  const [viewedResource, setViewedResource] = useState<{ bundleId: string; kind: ResourceKind } | null>(null);
  const [recording, setRecording] = useState(false);
  const deletion = useHistoryDeletion(onSessionExpired);
  const inFlight = useRef(false);
  const mounted = useRef(true);
  const active = useRef(activeId);
  const attempts = useRef<Record<string, Attempt>>({});
  const transcript = useRef<HTMLDivElement>(null);
  const draft = drafts[draftKey] ?? emptyDraft;
  const current = activeId === thread?.id ? thread : null;
  const messages = current?.messages;
  const lastBundle = messages?.reduce<string | null>((last, message) => message.resources?.id ?? last, null) ?? null;
  useStudyActivity(mode === "study" ? viewedResource?.bundleId ?? lastBundle : null,
    pendingOutput !== null, viewedResource?.kind);
  const sending = pendingOutput !== null;
  const composerDisabled = sending || deletion.deleting || Boolean(activeId && !current);
  const hasAudio = draft.files.some(isAudio);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void demoRequest<ThreadSummary[]>(`${api}${scopeQuery}`, "GET", undefined, controller.signal).then((result) => {
      setThreads(result);
      setListStatus("");
    }).catch((reason) => {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setListStatus("读取历史失败，刷新可重试。");
    });
    return () => controller.abort();
  }, [api, scopeQuery, onSessionExpired]);

  useEffect(() => {
    active.current = activeId;
    setReadError("");
    setError("");
    if (!activeId) return;
    const controller = new AbortController();
    void demoRequest<Thread>(`${api}/${encodeURIComponent(activeId)}${scopeQuery}`, "GET", undefined, controller.signal).then(setThread).catch((reason) => {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setReadError(reason instanceof DemoApiError ? reason.message : "无法读取这条对话，请重试。");
    });
    return () => controller.abort();
  }, [api, scopeQuery, activeId, onSessionExpired]);

  useEffect(() => {
    const scroll = transcript.current;
    if (scroll) scroll.scrollTop = messages?.length || sending ? scroll.scrollHeight : 0;
  }, [messages, sending]);

  function updateDraft(next: Draft) {
    const previous = attempts.current[draftKey];
    if (previous) attempts.current[draftKey] = { ...previous, requestId: crypto.randomUUID() };
    setDrafts((all) => ({ ...all, [draftKey]: next }));
    setError("");
  }

  function selectThread(id?: string) {
    if (inFlight.current || recording || deletion.deleting) return;
    setParams(id ? { id } : {});
  }

  function deleteThread(id: string) {
    void deletion.remove(`${api}/${encodeURIComponent(id)}${scopeQuery}`, () => {
      setThreads((history) => history.filter((item) => item.id !== id));
      delete attempts.current[id];
      setDrafts(({ [id]: _deleted, ...remaining }) => remaining);
      if (active.current === id) {
        setThread(null);
        setOpenHandout(null);
        setViewedResource(null);
        setParams({}, { replace: true });
      }
    });
  }

  function addFiles(files: File[]) {
    if (!files.length) return;
    const combined = [...draft.files, ...files];
    if (combined.length > 4 || combined.some((file) => file.size > 8 * 1024 * 1024)) {
      setError("每条消息最多 4 个附件，每个不超过 8 MB。");
      return;
    }
    if (english && (combined.filter(isAudio).length > 1 || combined.some((file) => isAudio(file) && file.size > 7 * 1024 * 1024))) {
      setError("每条消息最多一段语音，且音频不超过 7 MB。");
      return;
    }
    updateDraft({ ...draft, files: combined });
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current || recording || composerDisabled || (!draft.text.trim() && !draft.files.length)) return;
    const submitter = (event.nativeEvent as SubmitEvent).submitter;
    const output: Output = tutor && submitter instanceof HTMLButtonElement && submitter.value === "handout" ? "handout" : "reply";
    inFlight.current = true;
    setPendingOutput(output);
    setError("");
    try {
      const previous = attempts.current[draftKey];
      const attempt: Attempt = previous?.output === output ? previous : {
        requestId: crypto.randomUUID(), threadId: previous?.threadId ?? activeId, output,
      };
      attempts.current[draftKey] = attempt;
      if (!attempt.threadId) attempt.threadId = (await demoRequest<Thread>(`${api}${scopeQuery}`, "POST")).id;
      const form = new FormData();
      form.append("message", draft.text);
      form.append("request_id", attempt.requestId);
      if (output === "handout") form.append("output", output);
      draft.files.forEach((file) => form.append("files", file));
      const updated = await demoRequest<Thread>(`${api}/${attempt.threadId}/turns${scopeQuery}`, "POST", form);
      if (!mounted.current) return;
      delete attempts.current[draftKey];
      setDrafts((all) => ({ ...all, [draftKey]: emptyDraft }));
      const summary = { id: updated.id, title: updated.title, updated_at: updated.updated_at };
      setThreads((history) => [summary, ...history.filter((item) => item.id !== updated.id)]);
      if (active.current === activeId) {
        setThread(updated);
        if (!activeId) setParams({ id: updated.id }, { replace: true });
        if (output === "handout") {
          setOpenHandout(updated.messages.find((message) => message.request_id === attempt.requestId)?.handout ?? null);
        }
      }
    } catch (reason) {
      if (!mounted.current) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError(reason instanceof DemoApiError ? reason.message : "请求失败，输入与附件已保留，可以重试。");
    } finally {
      inFlight.current = false;
      if (mounted.current) setPendingOutput(null);
    }
  }

  return (
    <main className={`conversation-workspace${mode === "study" ? " course-conversation" : ""}`} aria-label={title}>
      <WorkspaceHeader title={title} size="compact" tone="study"
        context={custom ? "自定义智能体" : undefined}
        description={custom ? undefined : english ? "用文字、英语录音或手写英文照片开始对话。"
          : tutor ? "围绕知识点和课程资料提问，或生成可回看的图文讲义。"
          : "输入课程或知识点，在对话中查看讲义、图谱、讲解视频、训练题单和拓展阅读。"}
        actions={custom ? <>
          <Link className="secondary workspace-hero-link" to="/agents">返回智能体工具</Link>
          <Link className="secondary workspace-hero-link" to={`${agentPath(custom.id)}/settings${activeId ? `?thread=${encodeURIComponent(activeId)}` : ""}`}>编辑角色</Link>
        </> : mode !== "study" ? <Link className="secondary workspace-hero-link" to="/agents">返回智能体工具</Link> : undefined} />
      <aside className="conversation-history" aria-label="历史对话">
        <div className="history-header">
          <h2>历史对话</h2>
          <button className="secondary" type="button" disabled={sending || recording || deletion.deleting} onClick={() => selectThread()}>＋ 新对话</button>
        </div>
        <div className="history-list">
          {listStatus && <p className="profile-muted" role="status">{listStatus}</p>}
          {deletion.error && <p className="error" role="alert">{deletion.error}</p>}
          {!threads.length && !listStatus && <p className="profile-muted">开始对话后，记录会出现在这里。</p>}
          {threads.map((item) => (
            <div className="history-row" key={item.id}>
              <button className="history-entry" type="button" aria-current={activeId === item.id ? "true" : undefined}
                disabled={sending || recording || deletion.deleting} onClick={() => selectThread(item.id)} title={item.title}>
                <span>{item.title}</span><time dateTime={item.updated_at}>{dateFormat.format(new Date(item.updated_at))}</time>
              </button>
              <HistoryDeleteButton title={item.title} disabled={sending || recording || deletion.deleting}
                onDelete={() => deleteThread(item.id)} />
            </div>
          ))}
        </div>
      </aside>
      <section className="conversation-main" aria-label={title}>
        <div className="conversation-scroll" ref={transcript} aria-label="当前对话记录">
          {readError && <p className="error" role="alert">{readError}</p>}
          {activeId && !current && !readError && <p className="profile-muted" role="status">正在读取对话…</p>}
          {!messages?.length && (!activeId || current) && !(mode === "study" && sending) && (
            <div className="conversation-empty">
              <span className={`conversation-mark${english ? " english-conversation-mark" : ""}`} aria-hidden="true">
                {custom ? Array.from(custom.name)[0] : english ? "Aa" : tutor ? "课" : "学"}
              </span>
              <h2>{custom ? "开始对话" : english ? "今天想用英语聊什么？" : tutor ? "需要讲解哪份课程资料？" : "今天想学什么？"}</h2>
              {custom?.greeting && <p className="custom-agent-greeting">{custom.greeting}</p>}
              {!tutor && !custom && <div className="conversation-examples">
                {(english ? englishExamples : examples).map((example) => (
                  <button type="button" className="secondary" key={example} disabled={sending || recording}
                    onClick={() => updateDraft({ ...draft, text: example })}>{example}</button>
                ))}
              </div>}
            </div>
          )}
          {messages?.map((message, index) => (
            <article key={message.resources?.id ?? message.profile_suggestion?.id ?? index} className={`learning-message learning-${message.role}`}>
              <span className="speaker">{message.role === "user" ? "你" : mode === "study" ? assistantName : title}</span>
              <MessageAttachments attachments={message.attachments} />
              {message.role === "user" ? message.content && <p className="question-text">{message.content}</p> : message.handout ? (
                <div className="tutor-handout-card">
                  <h3>{message.handout.title}</h3>
                  <p>{message.handout.summary}</p>
                  <button className="secondary" type="button" onClick={() => setOpenHandout(message.handout ?? null)}>打开图文讲义</button>
                </div>
              ) : (
                <div className="learning-markdown"><Markdown skipHtml disallowedElements={["img"]}>{message.content}</Markdown></div>
              )}
              {message.resources && <CourseResources reference={message.resources} onSessionExpired={onSessionExpired} onView={setViewedResource} />}
              {index === (messages?.length ?? 0) - 1 && (message.profile_updated || message.resources) && (
                <p className="course-activity-note">
                  {message.resources ? "已记入知识基础" : "已更新学习画像"}
                  <Link to={message.resources ? "/profile#profile-knowledge" : "/profile#profile-dimensions"}>查看学习画像</Link>
                </p>
              )}
              {message.profile_suggestion && <ProfileSuggestion suggestion={message.profile_suggestion} onSessionExpired={onSessionExpired} />}
            </article>
          ))}
          {mode === "study" && sending && draft.text.trim() && <article className="learning-message learning-user">
            <span className="speaker">你</span><p className="question-text">{draft.text}</p>
          </article>}
          {sending && <p className="conversation-progress profile-muted" role="status">{pendingOutput === "handout" ? "正在编写讲义和绘制示意图…" : english && draft.files.length ? "正在识别附件并生成回复…" : mode === "study" ? "正在整理本轮学习需求…" : "正在生成回复…"}</p>}
        </div>

        <form className="learning-composer" aria-label="消息输入" onSubmit={(event) => void send(event)}>
          {error && <p className="error" role="alert">{error}</p>}
          {draft.files.length > 0 && <ul className="attachment-list">
            {draft.files.map((file, index) => (
              <li key={`${file.name}-${index}`}>
                <span title={file.name}>{file.name}</span>
                <button type="button" className="text-button" aria-label={`移除 ${file.name}`} disabled={sending || recording}
                  onClick={() => updateDraft({ ...draft, files: draft.files.filter((_, itemIndex) => itemIndex !== index) })}>×</button>
              </li>
            ))}
          </ul>}
          <PromptInput key={draftKey} label={custom ? "发送给自定义智能体的消息" : english ? "你的英语练习消息" : "你的学习问题"}
            placeholder={custom ? "输入消息，开始对话…" : english ? "输入英语消息，或添加语音与手写图片…" : tutor ? "输入问题、讲义主题或添加资料…" : "输入你想学习的问题…"}
            rows={2} maxLength={4000} value={draft.text} disabled={composerDisabled || recording}
            scope={mode} context={draft.files.length ? `本轮附有 ${draft.files.length} 个附件。` : ""}
            onChange={(text) => updateDraft({ ...draft, text })} onSessionExpired={onSessionExpired} />
          <div className="learning-composer-tools">
            {tutor && <label className="attachment-picker secondary">
              <input type="file" multiple accept={allowedFiles} disabled={composerDisabled}
                onChange={(event) => { addFiles(Array.from(event.target.files ?? [])); event.target.value = ""; }} />
              <span>＋ 添加资料</span>
            </label>}
            {tutor && <span className="profile-muted upload-formats">图片、PDF、DOCX、PPTX</span>}
            {english && <>
              <EnglishAudioRecorder key={draftKey} disabled={composerDisabled || hasAudio || draft.files.length >= 4}
                onBusyChange={setRecording} onFile={(file) => addFiles([file])} onError={setError} />
              <label className="attachment-picker secondary">
                <input type="file" aria-label="上传英语音频" accept={audioFiles} disabled={composerDisabled || recording || hasAudio || draft.files.length >= 4}
                  onChange={(event) => { addFiles(Array.from(event.target.files ?? [])); event.target.value = ""; }} />
                <span>上传音频</span>
              </label>
              <label className="attachment-picker secondary">
                <input type="file" aria-label="上传手写英文图片" multiple accept={imageFiles} disabled={composerDisabled || recording || draft.files.length >= 4}
                  onChange={(event) => { addFiles(Array.from(event.target.files ?? [])); event.target.value = ""; }} />
                <span>上传手写图片</span>
              </label>
            </>}
            <button className="primary" type="submit" disabled={composerDisabled || recording || (!draft.text.trim() && !draft.files.length)}>
              {pendingOutput === "reply" ? "发送中…" : "发送"}
            </button>
            {tutor && <button className="secondary handout-compose-button" type="submit" value="handout"
              disabled={composerDisabled || (!draft.text.trim() && !draft.files.length)}>
              {pendingOutput === "handout" ? "生成中…" : "生成图文讲义"}
            </button>}
          </div>
        </form>
      </section>
      {openHandout && <TutorHandoutDialog handout={openHandout} onClose={() => setOpenHandout(null)} />}
    </main>
  );
}
