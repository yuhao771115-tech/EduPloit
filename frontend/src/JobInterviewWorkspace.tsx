import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";
import { DemoApiError } from "./demoApi";
import { InterviewSession } from "./InterviewSession";
import { emptyTarget, fillTarget, interviewToolsPath, jobRequest, readResumes, resumeAgentPath, resumeStorageKey, writeResumes } from "./jobInterview";
import type { Career, ImportedResume, JobTarget, SavedResume } from "./jobInterview";
import { WorkspaceHeader } from "./WorkspaceHeader";
import "./jobInterview.css";

const fields: { key: keyof Omit<JobTarget, "experience">; label: string; placeholder: string }[] = [
  { key: "position", label: "意向岗位", placeholder: "例如后端开发工程师" },
  { key: "major", label: "专业", placeholder: "例如软件工程" },
  { key: "level", label: "求职阶段", placeholder: "例如实习、校招、社招" },
  { key: "company", label: "目标企业", placeholder: "例如某互联网公司" },
  { key: "city", label: "目标城市", placeholder: "例如杭州" },
  { key: "salary", label: "期望薪资", placeholder: "例如月薪 12～15k" },
  { key: "focus", label: "希望重点练习", placeholder: "例如项目追问、系统设计" },
];

export function JobInterviewWorkspace({ username, major, onSessionExpired }: {
  username: string;
  major?: string | null;
  onSessionExpired: () => void;
}) {
  const resumeKey = resumeStorageKey(username);
  const [target, setTarget] = useState<JobTarget>({ ...emptyTarget, major: major ?? "" });
  const [resumes, setResumes] = useState(() => readResumes(resumeKey));
  const [careers, setCareers] = useState<Career[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [inSession, setInSession] = useState(false);
  const request = useRef<AbortController | null>(null);
  const upload = useRef<HTMLInputElement>(null);
  const careerPopoverId = useId();
  const careerPopover = useRef<HTMLDivElement>(null);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    function refresh(event: StorageEvent) {
      if (event.key === resumeKey || event.key === null) setResumes(readResumes(resumeKey));
    }
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, [resumeKey]);

  async function run(message: string, action: (signal: AbortSignal) => Promise<void>) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy(message);
    setError("");
    setNotice("");
    try {
      await action(controller.signal);
    } catch (reason) {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      setError(reason instanceof Error ? reason.message : "请求未完成，请重试。");
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setBusy("");
    }
  }

  function saveResumes(items: SavedResume[]) {
    writeResumes(resumeKey, items);
    setResumes(items);
  }

  function importResume(file: File) {
    void run("正在提取求职信息…", async (signal) => {
      if (file.size > 8 * 1024 * 1024) throw new Error("请选择 8 MB 以内的简历。");
      const form = new FormData();
      form.append("file", file);
      const imported = await jobRequest<ImportedResume>("/resume", form, signal);
      if (signal.aborted) return;
      const id = crypto.randomUUID();
      saveResumes([{ ...imported, id }, ...readResumes(resumeKey)]);
      setTarget((current) => fillTarget(current, imported.target));
      setNotice(imported.truncated
        ? "已保存简历并填入提取到的信息。部分正文超出读取上限，请核对表单。"
        : "简历已保存在当前浏览器。请核对自动填写的信息。");
    });
  }

  function start(event: FormEvent) {
    event.preventDefault();
    if (busy || !target.position.trim()) return;
    setInSession(true);
  }

  return (
    <main className="workspace interview-workspace">
      <WorkspaceHeader title="模拟面试智能体" description={inSession ? target.position : "按意向岗位与数字人进行视频面试，结束后查看逐题反馈。"}
        tone="study" actions={inSession
          ? <button className="secondary" type="button" onClick={() => setInSession(false)}>返回面试准备</button>
          : <Link to={interviewToolsPath} className="secondary workspace-hero-link">返回面试大师</Link>} />
      {inSession ? <InterviewSession target={target} onSessionExpired={onSessionExpired} /> : (
        <div className="interview-setup">
          <section className="card interview-panel">
            <h2>岗位准备</h2>
            <form onSubmit={start}>
              <div className="interview-fields">
                {fields.map(({ key, label, placeholder }) => (
                  <label key={key} className="input-group">{label}{key === "position" && "（必填）"}
                    <input value={target[key]} required={key === "position"} maxLength={100} placeholder={placeholder}
                      onChange={(event) => setTarget({ ...target, [key]: event.target.value })} />
                  </label>
                ))}
                <label className="input-group interview-full-field">项目或实习经历
                  <textarea value={target.experience} rows={4} maxLength={1000} placeholder="简述你做过的事、负责的部分和成果"
                    onChange={(event) => setTarget({ ...target, experience: event.target.value })} />
                </label>
              </div>
              <div className="actions">
                <button type="submit" className="primary" disabled={!!busy || !target.position.trim()}>进入模拟面试</button>
              </div>
            </form>
          </section>
          <aside className="interview-tools">
            <section className="card interview-panel interview-tool-panel">
              <h2>智能职业推荐</h2>
              <p className="profile-muted">结合学习画像和已填写的信息，推荐可练习的岗位。</p>
              <button type="button" className="secondary" disabled={!!busy} onClick={() => void run("正在根据画像推荐…", async (signal) => {
                const result = await jobRequest<{ choices: Career[] }>("/careers", target, signal);
                if (!signal.aborted) setCareers(result.choices);
              })}>根据画像推荐</button>
              {careers.length > 0 && <>
                <button type="button" className="secondary interview-career-trigger" popoverTarget={careerPopoverId}
                  disabled={!!busy}>
                  查看推荐岗位（{careers.length}）<span aria-hidden="true" />
                </button>
                <div ref={careerPopover} id={careerPopoverId} className="interview-career-popover" popover="auto"
                  role="region" aria-label="推荐岗位详情">
                  <ul className="interview-list" aria-label="推荐岗位">
                    {careers.map((career, index) => <li key={`${career.position}-${index}`}>
                      <strong>{career.position}</strong>
                      <p>{career.reason}</p>
                      <button className="text-button" type="button" disabled={!!busy}
                        onClick={() => {
                          setTarget((current) => fillTarget(current, career));
                          setNotice(`已填入「${career.position}」及相关信息，你可以继续修改。`);
                          careerPopover.current?.hidePopover();
                        }}>用此岗位填表</button>
                    </li>)}
                  </ul>
                </div>
              </>}
            </section>
            <section className="card interview-panel interview-tool-panel">
              <h2>我的简历</h2>
              <p className="profile-muted">可直接导入在<Link to={resumeAgentPath}>简历修改智能体</Link>保存的简历，也可上传 PDF、DOCX 或 TXT。</p>
              <input ref={upload} type="file" accept=".pdf,.docx,.txt" hidden onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                event.currentTarget.value = "";
                if (file) importResume(file);
              }} />
              <button type="button" className="secondary" disabled={!!busy} onClick={() => upload.current?.click()}>选择简历并提取</button>
              {resumes.length > 0 && <ul className="interview-list interview-tool-list" aria-label="已保存的简历">
                {resumes.map((resume) => <li key={resume.id}>
                  <details name="interview-saved-resumes">
                    <summary>{resume.name}</summary>
                    <p className="interview-resume-text">{resume.text}</p>
                  </details>
                  <div className="interview-inline-actions">
                    <button type="button" className="text-button" disabled={!!busy} onClick={() => {
                      setTarget((current) => fillTarget(current, resume.target));
                      setNotice("已填入此简历的求职信息。");
                    }}>导入到面试</button>
                    <button type="button" className="text-button" disabled={!!busy} onClick={() => {
                      try {
                        saveResumes(readResumes(resumeKey).filter((item) => item.id !== resume.id));
                        setNotice("已从此浏览器删除简历。");
                      } catch (reason) {
                        setError(reason instanceof Error ? reason.message : "删除失败，请重试。");
                      }
                    }}>删除</button>
                  </div>
                </li>)}
              </ul>}
            </section>
          </aside>
          {(busy || notice) && <p className="profile-muted interview-status" role="status">{busy || notice}</p>}
          {error && <p className="error interview-status" role="alert">{error}</p>}
        </div>
      )}
    </main>
  );
}
