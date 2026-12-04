import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";
import { DemoApiError } from "./demoApi";
import { FilePicker } from "./FilePicker";
import { interviewToolsPath, jobRequest, readResumes, resumeStorageKey } from "./jobInterview";
import { WorkspaceHeader } from "./WorkspaceHeader";
import "./interviewPractice.css";

type Question = { category: string; question: string; guide: string };
type BankQuestion = Question & {
  company: string;
  role: string;
  year: number | null;
  source_kind: "reported" | "official";
  source_url: string;
};
type PracticeSet = {
  position: string;
  company: string;
  bank: BankQuestion[];
  questions: Question[];
  notice: string;
  truncated: boolean;
};

export function InterviewPracticeWorkspace({ username, onSessionExpired }: {
  username: string;
  onSessionExpired: () => void;
}) {
  const [position, setPosition] = useState("");
  const [company, setCompany] = useState("");
  const [resumeId, setResumeId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<PracticeSet | null>(null);
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState<Record<number, string>>({});
  const request = useRef<AbortController | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const questionContent = useRef<HTMLDivElement>(null);
  const storageKey = resumeStorageKey(username);
  const [resumes, setResumes] = useState(() => readResumes(storageKey));
  useEffect(() => {
    function refresh(event: StorageEvent) {
      if (event.key === storageKey || event.key === null) setResumes(readResumes(storageKey));
    }
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, [storageKey]);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (!result) return;
    title.current?.focus();
    if (questionContent.current) questionContent.current.scrollTop = 0;
  }, [result, index]);

  const saved = resumes.find((resume) => resume.id === resumeId);
  const questions = result ? [...result.bank, ...result.questions] : [];
  const question = questions[index];
  const source = result?.bank[index];

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.current) return;
    setError("");
    if (!position.trim() && !saved && !file) {
      setError("请填写目标职业，或上传、选择一份简历。");
      return;
    }
    if (file && (!/\.(pdf|docx|txt)$/i.test(file.name) || !file.size || file.size > 8 * 1024 * 1024)) {
      setError("请选择不超过 8 MB 的 PDF、DOCX 或 UTF-8 TXT 简历。");
      return;
    }
    const data = new FormData();
    data.set("position", position.trim() || saved?.target.position || "");
    data.set("company", company.trim());
    if (file) data.set("file", file);
    if (saved) {
      const context = saved.target.experience || saved.target.major;
      if (context) data.set("experience", context.slice(0, 1000));
      else data.set("file", new File([saved.text], "本地简历.txt", { type: "text/plain" }));
    }
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    try {
      const next = await jobRequest<PracticeSet>("/practice/sets", data, controller.signal);
      if (controller.signal.aborted) return;
      setResult(next);
      setIndex(0);
      setAnswers({});
    } catch (failure) {
      if (!controller.signal.aborted) {
        if (failure instanceof DemoApiError && failure.status === 401) onSessionExpired();
        else setError(failure instanceof DemoApiError ? failure.message : "生成失败，请稍后重试。");
      }
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <main className="workspace interview-practice-workspace">
    <WorkspaceHeader title="面试题目练习智能体" tone="study"
      actions={<Link className="secondary workspace-hero-link" to={interviewToolsPath}>返回面试大师</Link>} />
    <div className="interview-practice-grid">
      <form className="card interview-practice-form" onSubmit={(event) => void generate(event)}>
        <h2>出题条件</h2>
        <fieldset disabled={busy}>
          <label className="input-group">目标职业
            <input value={position} maxLength={100} placeholder="例如：后端开发实习生" onChange={(event) => setPosition(event.target.value)} />
          </label>
          <label className="input-group">目标企业（选填）
            <input value={company} maxLength={100} placeholder="例如：字节跳动" onChange={(event) => setCompany(event.target.value)} />
            <small>当前题库覆盖字节跳动、微软、亚马逊和谷歌的软件开发方向。</small>
          </label>
          <label className="input-group">上传简历（选填）
            <FilePicker ref={input} fileName={file?.name} accept=".pdf,.docx,.txt" aria-describedby="practice-resume-formats"
              onChange={(event) => {
                const selected = event.target.files?.[0] ?? null;
                setFile(selected);
                if (selected) setResumeId("");
              }} />
            <small id="practice-resume-formats">可选中文字的 PDF、DOCX 或 UTF-8 TXT，最大 8 MB。</small>
          </label>
          {resumes.length > 0 && <label className="input-group">从本地简历导入
            <select value={resumeId} onChange={(event) => {
              const selected = resumes.find((item) => item.id === event.target.value);
              setResumeId(event.target.value);
              if (selected) {
                setFile(null);
                if (input.current) input.current.value = "";
                if (!position.trim() && selected.target.position) setPosition(selected.target.position);
              }
            }}>
              <option value="">选择一份已保存的简历</option>
              {resumes.map((resume) => <option key={resume.id} value={resume.id}>{resume.name}</option>)}
            </select>
          </label>}
        </fieldset>
        <button type="submit" className="primary" disabled={busy}>{busy ? "正在筛题和生成…" : "生成练习题"}</button>
        {error && <p className="error" role="alert">{error}</p>}
      </form>
      <section className="card interview-practice-result" aria-label="题目练习" aria-busy={busy}>
        {result && question ? <>
          <div className="interview-practice-question-content" ref={questionContent}
            role="region" aria-label="当前练习题" tabIndex={0}>
            <header>
              <h2>{result.position}</h2>
              <p>{result.company && `${result.company} · `}{result.bank.length} 道来源题 · {result.questions.length} 道模拟题</p>
            </header>
            {result.notice && <p className="profile-muted">{result.notice}</p>}
            {result.truncated && <p className="profile-muted">简历较长，本次使用了正文节选。</p>}
            <article key={`${index}-${question.question}`}>
              <p className="interview-practice-source">
                {source ? <>
                  {source.source_kind === "reported" ? "候选人面经 · 改编" : "企业公开样题 · 改编"}
                  {` · ${source.role}`}{source.year && ` · ${source.year}`}
                </> : "AI 模拟题"} · {question.category}
              </p>
              <h3 ref={title} tabIndex={-1}>{question.question}</h3>
              {source && <a href={source.source_url} target="_blank" rel="noreferrer">查看题目来源</a>}
              <label className="input-group">我的作答（选填）
                <textarea rows={3} maxLength={2500} value={answers[index] ?? ""}
                  onChange={(event) => setAnswers((current) => ({ ...current, [index]: event.target.value }))} />
              </label>
              <details><summary>查看回答思路</summary><p>{question.guide}</p></details>
            </article>
          </div>
          <footer aria-label="题目导航">
            <button className="secondary" disabled={index === 0 || busy} onClick={() => setIndex(index - 1)}>上一题</button>
            <span aria-live="polite">{index + 1} / {questions.length}</span>
            <button className="secondary" disabled={index === questions.length - 1 || busy} onClick={() => setIndex(index + 1)}>下一题</button>
          </footer>
        </> : <p className="profile-muted" role="status">{busy ? "正在准备练习题…" : "填写目标职业或选择简历，即可开始练习。"}</p>}
      </section>
    </div>
  </main>;
}
