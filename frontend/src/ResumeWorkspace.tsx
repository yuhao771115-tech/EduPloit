import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import { emptyTarget, interviewToolsPath, jobInterviewApi, jobInterviewPath, readResumes, resumeStorageKey, writeResumes } from "./jobInterview";
import { WorkspaceHeader } from "./WorkspaceHeader";
import "./resumeWorkspace.css";

const api = `${jobInterviewApi}/resume-agent`;
const maxFileBytes = 8 * 1024 * 1024;
const personalFields = [
  { key: "name", label: "姓名", maxLength: 60, required: true },
  { key: "position", label: "意向岗位", maxLength: 100 },
  { key: "phone", label: "电话", maxLength: 100, type: "tel" },
  { key: "email", label: "邮箱", maxLength: 100, type: "email" },
  { key: "city", label: "城市", maxLength: 100 },
] as const;
const sections = [
  { key: "summary", label: "个人简介", placeholder: "用两三句话概括你的方向和优势" },
  { key: "education", label: "教育经历", placeholder: "学校｜专业及学历｜起止时间\n- 核心课程：填写与岗位相关的课程" },
  { key: "experience", label: "实习与工作经历", placeholder: "机构｜岗位｜起止时间\n- 主要贡献：写明你负责的工作" },
  { key: "projects", label: "项目经历", placeholder: "项目名称｜角色\n- 项目成果：填写可验证的结果" },
  { key: "research", label: "科研经历", placeholder: "课题或论文名称｜角色\n- 负责工作：写明方法、贡献或成果" },
  { key: "skills", label: "专业技能", placeholder: "与岗位相关的技术、工具和语言能力" },
  { key: "awards", label: "证书与荣誉", placeholder: "证书或奖项、颁发单位和时间" },
] as const;
type DraftKey = typeof personalFields[number]["key"] | typeof sections[number]["key"];
type Draft = Partial<Record<DraftKey, string>>;
type Template = { id: string; name: string; description: string; source_url: string | null };
type Review = {
  filename: string;
  truncated: boolean;
  summary: string;
  strengths: string[];
  suggestions: { section: string; priority: string; evidence: string; advice: string; example: string }[];
};

async function downloadResume(draft: Draft, template: string, signal: AbortSignal) {
  const response = await fetch(`/api/profile-demo${api}/pdf`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...draft, template }),
    signal,
  });
  if (!response.ok || !response.headers.get("Content-Type")?.startsWith("application/pdf")) {
    const error = await response.json().catch(() => null);
    throw new DemoApiError(response.status, typeof error?.detail === "string" ? error.detail : "简历生成失败，请检查填写内容后重试。");
  }
  const pdf = await response.blob();
  signal.throwIfAborted();
  const url = URL.createObjectURL(pdf);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${draft.name?.trim().replace(/[\\/:*?"<>|]/g, "_") || "个人"}-简历.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function saveGeneratedResume(username: string, draft: Draft) {
  const key = resumeStorageKey(username);
  const items = readResumes(key);
  const text = [...personalFields, ...sections].flatMap(({ key, label }) => {
    const value = draft[key]?.trim();
    return value ? [`${label}：${value}`] : [];
  }).join("\n\n");
  const existing = items.find((item) => item.text === text);
  if (existing) return existing.name;
  const date = new Intl.DateTimeFormat("sv-SE").format(new Date());
  const base = [draft.name?.trim(), draft.position?.trim(), date].filter(Boolean).join(" · ");
  let name = base;
  for (let suffix = 2; items.some((item) => item.name === name); suffix++) name = `${base} (${suffix})`;
  const experience = [draft.projects?.trim().slice(0, 320), draft.experience?.trim().slice(0, 320),
    draft.research?.trim().slice(0, 160), draft.skills?.trim().slice(0, 95), draft.education?.trim().slice(0, 95)].filter(Boolean).join("\n");
  writeResumes(key, [{ id: crypto.randomUUID(), name, text, truncated: false,
    target: { ...emptyTarget, position: draft.position?.trim() ?? "", experience } }, ...items]);
  return name;
}

export function ResumeWorkspace({ username, onSessionExpired }: { username: string; onSessionExpired: () => void }) {
  const [mode, setMode] = useState<"build" | "review">("build");
  const [draft, setDraft] = useState<Draft>({});
  const [templates, setTemplates] = useState<Template[]>([]);
  const [templateId, setTemplateId] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [previewFailed, setPreviewFailed] = useState(false);
  const [generated, setGenerated] = useState<Draft | null>(null);
  const [savedName, setSavedName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [position, setPosition] = useState("");
  const [review, setReview] = useState<Review | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const request = useRef<AbortController | null>(null);
  const templatePicker = useRef<HTMLDialogElement>(null);
  const template = templates.find(({ id }) => id === templateId);

  useEffect(() => () => request.current?.abort(), []);

  function changeMode(next: typeof mode) {
    if (next === mode) return;
    if (next === "build") setFile(null);
    setMode(next);
    setError("");
    setStatus("");
  }

  function updateDraft(key: DraftKey, value: string) {
    setDraft((current) => ({ ...current, [key]: value }));
    setGenerated(null);
    setSavedName("");
    setStatus("");
  }

  async function run(action: (signal: AbortSignal) => Promise<void>) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setError("");
    setStatus("");
    try {
      await action(controller.signal);
    } catch (failure) {
      if (!controller.signal.aborted) {
        if (failure instanceof DemoApiError && failure.status === 401) onSessionExpired();
        else setError(failure instanceof DemoApiError ? failure.message : "请求失败，请稍后重试。");
      }
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  function build(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.current) return;
    setError("");
    setStatus("");
    if (!draft.name?.trim() || !sections.some(({ key }) => draft[key]?.trim())) {
      setError("请填写姓名，并至少填写一项简历正文。");
      return;
    }
    setPreviewFailed(false);
    templatePicker.current?.showModal();
    setModalOpen(true);
    if (templates.length) return;
    loadTemplates();
  }

  function loadTemplates() {
    void run(async (signal) => {
      const available = await demoRequest<Template[]>(`${api}/templates`, "GET", undefined, signal);
      if (signal.aborted) return;
      setTemplates(available);
      setTemplateId(available[0]?.id ?? "");
    });
  }

  function exportResume() {
    if (!template) return;
    void run(async (signal) => {
      await downloadResume(draft, template.id, signal);
      if (signal.aborted) return;
      setGenerated(draft);
      setSavedName("");
      setStatus("PDF 已生成并开始下载。");
      templatePicker.current?.close();
    });
  }

  function saveLocally() {
    if (!generated) return;
    setError("");
    try {
      setSavedName(saveGeneratedResume(username, generated));
      setStatus("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "简历保存失败，请重试。");
    }
  }

  function analyze(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.current) return;
    if (!file || file.size === 0 || file.size > maxFileBytes || !/\.(pdf|docx|txt)$/i.test(file.name)) {
      setError("请选择不超过 8 MB 的 PDF、DOCX 或 UTF-8 TXT 简历。");
      return;
    }
    const body = new FormData();
    body.set("file", file);
    body.set("position", position.trim());
    void run(async (signal) => {
      const result = await demoRequest<Review>(`${api}/analysis`, "POST", body, signal);
      if (!signal.aborted) setReview(result);
    });
  }

  return <main className="workspace resume-workspace">
    <WorkspaceHeader title="简历修改智能体" tone="study"
      actions={<Link to={interviewToolsPath} className="secondary workspace-hero-link">返回面试大师</Link>} />
    <nav className="resume-modes" aria-label="简历功能">
      <button type="button" className="secondary" aria-pressed={mode === "build"} disabled={busy}
        onClick={() => changeMode("build")}>制作简历</button>
      <button type="button" className="secondary" aria-pressed={mode === "review"} disabled={busy}
        onClick={() => changeMode("review")}>简历分析</button>
    </nav>
    {mode === "build" ? <form className="card resume-form" onSubmit={build}>
      <fieldset className="resume-fields" disabled={busy}>
        <legend>个人信息</legend>
        <div className="resume-field-grid">
          {personalFields.map((field) => <label key={field.key}>
            {field.label}{field.key === "name" && "（必填）"}
            <input value={draft[field.key] ?? ""} maxLength={field.maxLength}
              type={"type" in field ? field.type : "text"} required={"required" in field}
              onChange={(event) => updateDraft(field.key, event.target.value)} />
          </label>)}
        </div>
      </fieldset>
      <fieldset className="resume-fields" disabled={busy}>
        <legend>简历正文</legend>
        <p className="resume-format-hint">新版模板将「项目名称｜角色」分列排版，行首输入「- 」可添加要点。</p>
        <div className="resume-field-grid">
          {sections.map(({ key, label, placeholder }) => <label key={key}>
            {label}
            <textarea rows={3} maxLength={2200} placeholder={placeholder} value={draft[key] ?? ""}
              onChange={(event) => updateDraft(key, event.target.value)} />
          </label>)}
        </div>
      </fieldset>
      {!modalOpen && error && <p className="error" role="alert">{error}</p>}
      {status && <p className="profile-muted" role="status">{status}</p>}
      {savedName && <p className="profile-muted" role="status">已保存「{savedName}」。可在模拟面试的「我的简历」直接导入。</p>}
      <div className="resume-actions">
        <button type="submit" className="primary" disabled={busy}>自动生成简历</button>
        {generated && !savedName && <button type="button" className="secondary" disabled={busy} onClick={saveLocally}>保存简历信息到本地</button>}
        {savedName && <Link to={jobInterviewPath} className="secondary">前往模拟面试</Link>}
      </div>
    </form> : <>
      <form className="card resume-form" onSubmit={analyze}>
        <fieldset className="resume-fields" disabled={busy}>
          <legend>上传已有简历</legend>
          <div className="resume-field-grid">
            <label>简历文件
              <input type="file" accept=".pdf,.docx,.txt" required aria-describedby="resume-file-formats"
                onChange={(event) => { setFile(event.target.files?.[0] ?? null); setReview(null); setError(""); }} />
              <small id="resume-file-formats">支持可选中文字的 PDF、DOCX 和 UTF-8 TXT，最大 8 MB。</small>
            </label>
            <label>目标岗位（选填）
              <input maxLength={100} placeholder="例如：后端开发实习生" value={position}
                onChange={(event) => setPosition(event.target.value)} />
            </label>
          </div>
        </fieldset>
        {error && <p className="error" role="alert">{error}</p>}
        <button type="submit" className="primary resume-action" disabled={busy}>{busy ? "正在分析简历…" : "开始分析"}</button>
      </form>
      {review && <section className="card resume-review" aria-labelledby="resume-review-title" aria-busy={busy}>
        <h2 id="resume-review-title">分析报告</h2>
        <p className="profile-muted">{review.filename}{review.truncated && " · 本次分析基于文件节选"}</p>
        <p>{review.summary}</p>
        {review.strengths.length > 0 && <><h3>值得保留</h3><ul>{review.strengths.map((item, index) => <li key={index}>{item}</li>)}</ul></>}
        <h3>修改建议</h3>
        <ol className="resume-suggestions">
          {review.suggestions.map((item, index) => <li key={index}>
            <h4>{item.section}<small>{item.priority}</small></h4>
            <blockquote>{item.evidence}</blockquote>
            <p>{item.advice}</p>
            {item.example && <p><strong>改写示例</strong> {item.example}</p>}
          </li>)}
        </ol>
      </section>}
    </>}
    <dialog className="resume-dialog" ref={templatePicker} aria-labelledby="resume-dialog-title"
      onClose={() => setModalOpen(false)} onCancel={(event) => { if (busy) event.preventDefault(); }}>
      <header className="resume-dialog-header">
        <h2 id="resume-dialog-title">选择简历模板</h2>
        <button type="button" className="secondary" disabled={busy} onClick={() => templatePicker.current?.close()}>关闭</button>
      </header>
      <div className="resume-dialog-grid">
        <fieldset className="resume-fields resume-template-list" disabled={busy} aria-label="可用模板">
          {templates.map(({ id, name, description }) => <label className="resume-template" key={id}>
            <input type="radio" name="resume-template" checked={templateId === id}
              onChange={() => { setTemplateId(id); setPreviewFailed(false); }} />
            <span><strong>{name}</strong><small>{description}</small></span>
          </label>)}
          {!templates.length && (busy ? <p role="status">正在加载模板…</p>
            : <button type="button" className="secondary" onClick={loadTemplates}>重新加载模板</button>)}
        </fieldset>
        {modalOpen && template && <figure className="resume-preview">
          <figcaption>{template.name} · 示例简历
            <span className="resume-preview-links">
              <a href={`/api/profile-demo${api}/templates/${template.id}/preview`} target="_blank" rel="noreferrer">查看大图</a>
              {template.source_url && <a href={template.source_url} target="_blank" rel="noreferrer">模板来源</a>}
            </span>
          </figcaption>
          {previewFailed ? <p role="status">预览暂不可用，仍可生成 PDF。</p>
            : <img key={template.id} src={`/api/profile-demo${api}/templates/${template.id}/preview`}
              alt={`${template.name}的简历示例`} onError={() => setPreviewFailed(true)} />}
        </figure>}
      </div>
      {modalOpen && error && <p className="error" role="alert">{error}</p>}
      <footer className="resume-dialog-footer">
        <button type="button" className="primary" disabled={!template || busy} onClick={exportResume}>
          {busy && template ? "正在生成 PDF…" : "生成并下载 PDF"}
        </button>
      </footer>
    </dialog>
  </main>;
}
