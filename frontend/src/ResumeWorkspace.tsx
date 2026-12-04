import { useEffect, useRef, useState } from "react";
import type { CSSProperties, FormEvent } from "react";
import { Link } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import { FilePicker } from "./FilePicker";
import { emptyTarget, interviewToolsPath, jobInterviewApi, readResumes, resumeStorageKey, writeResumes } from "./jobInterview";
import type { ResumeDraft as Draft, SavedResume } from "./jobInterview";
import { WorkspaceHeader } from "./WorkspaceHeader";
import "./resumeWorkspace.css";

const api = `${jobInterviewApi}/resume-agent`;
const maxFileBytes = 8 * 1024 * 1024;
const personalFields = [
  { key: "name", label: "姓名", maxLength: 60 },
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
type TemplateDesign = { color: string; centered: boolean; decoration: string; name_size: number; section_gap: number };
type Template = {
  id: string;
  name: string;
  description: string;
  source_url: string | null;
  design?: TemplateDesign;
};
// Older servers send template IDs and samples without the editable layout settings.
const classicDesign: TemplateDesign = { color: "#263951", centered: true, decoration: "header", name_size: 26, section_gap: 11 };
const legacyDesigns: Record<string, TemplateDesign> = {
  "scholar-blue": { color: "#205994", centered: true, decoration: "scholar", name_size: 25, section_gap: 9 },
  "navy-banner": { color: "#213959", centered: false, decoration: "banner", name_size: 25, section_gap: 10 },
  "jade-portfolio": { color: "#176255", centered: false, decoration: "portfolio", name_size: 27, section_gap: 10 },
  accent: { color: "#0e6c63", centered: false, decoration: "band", name_size: 26, section_gap: 11 },
  engineeringresumes: { color: "#20242a", centered: true, decoration: "section", name_size: 25, section_gap: 14 },
  moderncv: { color: "#245684", centered: false, decoration: "marker", name_size: 25, section_gap: 15 },
  sb2nov: { color: "#1f2125", centered: true, decoration: "section", name_size: 22, section_gap: 8 },
};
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

const draftFields = [...personalFields, ...sections];
const dateFormat = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium" });

function resumeText(draft: Draft) {
  return draftFields.flatMap(({ key, label }) => {
    const value = draft[key]?.trim();
    return value ? [`${label}：${value}`] : [];
  }).join("\n\n");
}

function restoreDraft(resume: SavedResume): Draft {
  const labels = new Map(draftFields.map(({ key, label }) => [String(label), key]));
  const headings = [...resume.text.matchAll(new RegExp(`(?:^|\n\n)(${[...labels.keys()].join("|")})：`, "g"))];
  if (headings[0]?.index !== 0 || headings[0][1] !== "姓名") {
    return { position: resume.target.position, city: resume.target.city, experience: resume.target.experience };
  }
  const fields: Draft = {};
  headings.forEach((heading, index) => {
    const key = labels.get(heading[1]);
    if (key) {
      const value = resume.text.slice(heading.index + heading[0].length, headings[index + 1]?.index).trim();
      fields[key] = value.slice(0, personalFields.find((field) => field.key === key)?.maxLength ?? 2200);
    }
  });
  return fields;
}

function TemplateCard({ template, onSelect }: { template: Template; onSelect: () => void }) {
  const [previewFailed, setPreviewFailed] = useState(false);
  return <button type="button" className="resume-template-card" onClick={onSelect}>
    <span className="resume-template-thumb">
      {previewFailed ? <span>示例预览暂不可用</span> : <img
        src={`/api/profile-demo${api}/templates/${template.id}/preview`}
        alt="" loading="lazy" decoding="async" onError={() => setPreviewFailed(true)} />}
    </span>
    <span className="resume-template-info">
      <strong>{template.name}</strong>
      <span>{template.description}</span>
      <span className="resume-template-choose">使用此模板 <span aria-hidden="true">↗</span></span>
    </span>
  </button>;
}

function ResumePaper({ template, draft, busy, onChange }: {
  template: Template;
  draft: Draft;
  busy: boolean;
  onChange: (key: DraftKey, value: string) => void;
}) {
  const design = template.design ?? legacyDesigns[template.id] ?? classicDesign;
  const style = {
    "--resume-accent": design.color,
    "--resume-name-size": `${design.name_size / 12}em`,
    "--resume-section-gap": `${design.section_gap + 6}px`,
  } as CSSProperties;
  function personalInput(field: typeof personalFields[number]) {
    return <input key={field.key} className={`resume-${field.key}`}
      aria-label={field.label} placeholder={field.label} value={draft[field.key] ?? ""} maxLength={field.maxLength}
      type={"type" in field ? field.type : "text"} onChange={(event) => onChange(field.key, event.target.value)} />;
  }
  return <fieldset className="resume-paper" disabled={busy} aria-label={`${template.name}简历正文`}
    data-layout={design.decoration} data-centered={design.centered} style={style}>
    <div className="resume-paper-header">
      {personalFields.slice(0, 2).map(personalInput)}
      <div className="resume-paper-contacts">{personalFields.slice(2).map(personalInput)}</div>
    </div>
    <div className="resume-paper-body">
      {sections.map(({ key, label, placeholder }) => <label key={key} className="resume-paper-section">
        <span>{label}</span>
        <textarea rows={2} maxLength={2200} value={draft[key] ?? ""} placeholder={placeholder}
          onChange={(event) => onChange(key, event.target.value)} />
      </label>)}
    </div>
  </fieldset>;
}

export function ResumeWorkspace({ username, onSessionExpired }: { username: string; onSessionExpired: () => void }) {
  const storageKey = resumeStorageKey(username);
  const [mode, setMode] = useState<"build" | "library" | "review">("build");
  const [resumes, setResumes] = useState(() => readResumes(storageKey));
  const [selectedId, setSelectedId] = useState("");
  const [editing, setEditing] = useState<SavedResume | null>(null);
  const [legacySource, setLegacySource] = useState<SavedResume | null>(null);
  const [draft, setDraft] = useState<Draft>({});
  const [dirty, setDirty] = useState(false);
  const [templates, setTemplates] = useState<Template[] | null>(null);
  const [templateId, setTemplateId] = useState("");
  const [choosing, setChoosing] = useState(true);
  const [templateError, setTemplateError] = useState("");
  const [templateAttempt, setTemplateAttempt] = useState(0);
  const [file, setFile] = useState<File | null>(null);
  const [position, setPosition] = useState("");
  const [review, setReview] = useState<Review | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const request = useRef<AbortController | null>(null);
  const editorTitle = useRef<HTMLHeadingElement>(null);
  const template = templates?.find(({ id }) => id === templateId);
  const selected = resumes.find(({ id }) => id === selectedId) ?? resumes[0];
  const showingEditor = mode === "build" && !choosing && Boolean(template);

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (showingEditor) editorTitle.current?.focus();
  }, [showingEditor, templateId]);
  useEffect(() => {
    function refresh(event: StorageEvent) {
      if (event.key === storageKey || event.key === null) setResumes(readResumes(storageKey));
    }
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, [storageKey]);
  useEffect(() => {
    const controller = new AbortController();
    demoRequest<Template[]>(`${api}/templates`, "GET", undefined, controller.signal).then((available) => {
      if (!controller.signal.aborted) setTemplates(available);
    }).catch((failure) => {
      if (controller.signal.aborted) return;
      if (failure instanceof DemoApiError && failure.status === 401) onSessionExpired();
      else setTemplateError("模板加载失败，请重试。");
    });
    return () => controller.abort();
  }, [templateAttempt, onSessionExpired]);

  function changeMode(next: typeof mode) {
    setMode(next);
    setError("");
    setStatus("");
  }

  function openDraft(resume?: SavedResume) {
    if (dirty && !window.confirm("当前简历还有未保存的修改。要放弃这些修改吗？")) return;
    setDraft(resume?.document?.fields ?? (resume ? restoreDraft(resume) : {}));
    setTemplateId(resume?.document?.templateId ?? "");
    setChoosing(!resume?.document);
    setEditing(resume?.document ? resume : null);
    setLegacySource(resume && !resume.document ? resume : null);
    setDirty(false);
    changeMode("build");
  }

  function selectTemplate(id: string) {
    if (templateId !== id && (editing || resumeText(draft))) setDirty(true);
    setTemplateId(id);
    setChoosing(false);
    setError("");
    setStatus("");
  }

  function updateDraft(key: DraftKey, value: string) {
    setDraft((current) => ({ ...current, [key]: value }));
    setDirty(true);
    setError("");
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

  function exportResume() {
    if (!template) return;
    if (!draft.name?.trim() || !sections.some(({ key }) => draft[key]?.trim())) {
      setError("下载 PDF 前，请填写姓名和至少一项简历正文。");
      return;
    }
    void run(async (signal) => {
      await downloadResume(draft, template.id, signal);
      if (!signal.aborted) setStatus("PDF 已生成并开始下载。");
    });
  }

  function saveLocally(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !template) return;
    setError("");
    setStatus("");
    const text = resumeText(draft);
    if (!text) {
      setError("请填写至少一项内容再保存。");
      return;
    }
    const items = readResumes(storageKey);
    const current = editing && items.find((item) => item.id === editing.id);
    if (editing && (!current || current.document?.updatedAt !== editing.document?.updatedAt)) {
      setError("这份简历已在另一个页面修改或删除。请到「我的简历」重新打开。");
      return;
    }
    const base = [draft.name?.trim() || "未命名简历", draft.position?.trim()].filter(Boolean).join(" · ");
    let name = base;
    for (let suffix = 2; items.some((item) => item.id !== editing?.id && item.name === name); suffix++) {
      name = `${base} (${suffix})`;
    }
    const experience = [draft.projects?.trim().slice(0, 320), draft.experience?.trim().slice(0, 320),
      draft.research?.trim().slice(0, 160), draft.skills?.trim().slice(0, 95), draft.education?.trim().slice(0, 95)].filter(Boolean).join("\n");
    try {
      const saved: SavedResume = {
        id: editing?.id ?? crypto.randomUUID(),
        name,
        text,
        truncated: false,
        target: { ...(editing?.target ?? legacySource?.target ?? emptyTarget),
          position: draft.position?.trim() ?? "", city: draft.city?.trim() ?? "", experience },
        document: { templateId: template.id, fields: draft, updatedAt: new Date().toISOString() },
      };
      const updated = [saved, ...items.filter((item) => item.id !== saved.id)];
      writeResumes(storageKey, updated);
      setResumes(updated);
      setEditing(saved);
      setSelectedId(saved.id);
      setLegacySource(null);
      setDirty(false);
      setStatus("已保存到我的简历。");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "简历保存失败，请重试。");
    }
  }

  function deleteResume(resume: SavedResume) {
    if (!window.confirm(`删除「${resume.name}」？这会移除当前浏览器中保存的这份简历。`)) return;
    setError("");
    try {
      const updated = readResumes(storageKey).filter(({ id }) => id !== resume.id);
      writeResumes(storageKey, updated);
      setResumes(updated);
      if (selectedId === resume.id) setSelectedId("");
      if (editing?.id === resume.id) {
        setEditing(null);
        setDraft({});
        setTemplateId("");
        setChoosing(true);
        setDirty(false);
      }
      setStatus("简历已删除。");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "简历删除失败，请重试。");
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
      <button type="button" className="secondary" aria-pressed={mode === "library"} disabled={busy}
        onClick={() => changeMode("library")}>我的简历{resumes.length > 0 && `（${resumes.length}）`}</button>
      <button type="button" className="secondary" aria-pressed={mode === "review"} disabled={busy}
        onClick={() => changeMode("review")}>简历分析</button>
    </nav>

    {mode === "build" && (choosing || !template) && <section className="card resume-gallery" aria-labelledby="resume-template-title">
      <div className="resume-toolbar">
        <div>
          <h2 id="resume-template-title">{template ? "更换简历模板" : "选择简历模板"}</h2>
          {legacySource ? <p className="profile-muted">将从「{legacySource.name}」创建一份新简历。</p>
            : <p className="profile-muted">选好版式后，直接在模板上填写。</p>}
        </div>
        {template && <button type="button" className="secondary" onClick={() => setChoosing(false)}>返回填写</button>}
      </div>
      {templateError ? <div className="resume-actions">
        <p className="error" role="alert">{templateError}</p>
        <button type="button" className="secondary" onClick={() => { setTemplateError(""); setTemplateAttempt((count) => count + 1); }}>重新加载</button>
      </div> : templates === null ? <p className="profile-muted" role="status">正在加载简历模板…</p>
        : templates.length ? <div className="resume-template-grid">
          {templates.map((item) => <TemplateCard key={item.id} template={item} onSelect={() => selectTemplate(item.id)} />)}
        </div> : <p className="profile-muted">当前没有可用的简历模板。</p>}
    </section>}

    {mode === "build" && !choosing && template && <form className="resume-editor" onSubmit={saveLocally} noValidate>
      <div className="card resume-editor-bar">
        <div className="resume-toolbar">
          <div>
            <h2 ref={editorTitle} tabIndex={-1}>{template.name}</h2>
            <p className="profile-muted">{dirty ? "有未保存的修改" : editing?.name ?? "点击页面上的字段开始填写"}</p>
          </div>
          <div className="resume-actions">
            <button type="button" className="secondary" disabled={busy} onClick={() => setChoosing(true)}>更换模板</button>
            <button type="button" className="secondary" disabled={busy} onClick={exportResume}>{busy ? "正在生成 PDF…" : "下载 PDF"}</button>
            <button type="submit" className="primary" disabled={busy}>保存简历</button>
          </div>
        </div>
        <p className="resume-format-hint">用「｜」分隔经历标题与时间等信息，用「- 」开头列要点。PDF 仅排入已填写的内容。
          {template.source_url && <> <a href={template.source_url} target="_blank" rel="noreferrer">模板来源</a></>}
        </p>
        {legacySource && <details className="resume-original">
          <summary>查看原简历，补充未带入的内容</summary>
          <p>{legacySource.text}</p>
        </details>}
        {error && <p className="error" role="alert">{error}</p>}
        {status && <p className="profile-muted" role="status">{status}</p>}
      </div>
      <ResumePaper template={template} draft={draft} busy={busy} onChange={updateDraft} />
    </form>}

    {mode === "library" && <section className="card resume-library" aria-labelledby="resume-library-title">
      <div className="resume-toolbar">
        <div>
          <h2 id="resume-library-title">我的简历</h2>
          <p className="profile-muted">简历保存在当前浏览器，可在模拟面试和面试题目练习中导入。</p>
        </div>
        <button type="button" className="primary" onClick={() => openDraft()}>新建简历</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {status && <p className="profile-muted" role="status">{status}</p>}
      {selected ? <div className="resume-library-grid">
        <ul className="resume-library-list" aria-label="已保存的简历">
          {resumes.map((resume) => <li key={resume.id}>
            <button type="button" className="secondary resume-library-item" aria-pressed={selected.id === resume.id}
              onClick={() => { setSelectedId(resume.id); setError(""); setStatus(""); }}>
              <strong>{resume.name}</strong>
              <small>{resume.document ? dateFormat.format(new Date(resume.document.updatedAt)) : "已有简历"}</small>
            </button>
          </li>)}
        </ul>
        <article className="resume-library-detail" aria-labelledby="resume-detail-title">
          <div className="resume-toolbar">
            <h3 id="resume-detail-title">{selected.name}</h3>
            <div className="resume-actions">
              <button type="button" className="secondary" onClick={() => openDraft(selected)}>
                {selected.document ? "编辑简历" : "套用模板另存"}
              </button>
              <button type="button" className="secondary resume-delete" onClick={() => deleteResume(selected)}>删除</button>
            </div>
          </div>
          {selected.truncated && <p className="profile-muted">这里显示导入时提取的正文节选。</p>}
          <p className="resume-library-text">{selected.text}</p>
        </article>
      </div> : <p className="resume-empty">暂无已保存的简历。</p>}
    </section>}

    {mode === "review" && <>
      <form className="card resume-form" onSubmit={analyze}>
        <fieldset className="resume-fields" disabled={busy}>
          <legend>上传已有简历</legend>
          <div className="resume-field-grid">
            <label className="input-group">简历文件
              <FilePicker fileName={file?.name} accept=".pdf,.docx,.txt" required aria-describedby="resume-file-formats"
                onChange={(event) => { setFile(event.target.files?.[0] ?? null); setReview(null); setError(""); }} />
              <small id="resume-file-formats">支持可选中文字的 PDF、DOCX 和 UTF-8 TXT，最大 8 MB。</small>
            </label>
            <label className="input-group">目标岗位（选填）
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
  </main>;
}
