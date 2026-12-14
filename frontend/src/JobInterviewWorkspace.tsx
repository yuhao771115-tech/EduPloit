import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";
import { DemoApiError } from "./demoApi";
import { InterviewCareerPicker } from "./InterviewCareerPicker";
import { InterviewSession } from "./InterviewSession";
import { emptyTarget, fillTarget, careerToolsPath, jobRequest, readResumes, resumeAgentPath, resumeStorageKey, writeResumes } from "./jobInterview";
import { readInterviewResume, recognizeResume, resumeTarget } from "./interviewResume";
import { FolderIcon, ResumeCabinet } from "./ResumeCabinet";
import type { Career, JobTarget, SavedResume } from "./jobInterview";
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
const recognizing = "正在识别简历并填写岗位信息…";
const recommending = "正在根据画像推荐…";
type FormImport = { base: JobTarget; filled: JobTarget; message: string };

function undoImport(target: JobTarget, imported: FormImport | null) {
  if (!imported) return target;
  const restored = { ...target };
  for (const key of Object.keys(restored) as (keyof JobTarget)[]) {
    if (restored[key] === imported.filled[key]) restored[key] = imported.base[key];
  }
  return restored;
}

export function JobInterviewWorkspace({ username, major, onSessionExpired }: {
  username: string;
  major?: string | null;
  onSessionExpired: () => void;
}) {
  const resumeKey = resumeStorageKey(username);
  const [target, setTarget] = useState<JobTarget>({ ...emptyTarget, major: major ?? "" });
  const [resumes, setResumes] = useState(() => readResumes(resumeKey));
  const [cabinetOpen, setCabinetOpen] = useState(false);
  const [resumeImport, setResumeImport] = useState<FormImport | null>(null);
  const [careerImport, setCareerImport] = useState<FormImport | null>(null);
  const lastImport = careerImport ?? resumeImport;
  const preparation = useRef<HTMLElement>(null);
  const [careers, setCareers] = useState<Career[]>([]);
  const [careerPickerOpen, setCareerPickerOpen] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [inSession, setInSession] = useState(false);
  const request = useRef<AbortController | null>(null);
  const upload = useRef<HTMLInputElement>(null);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (!lastImport) return;
    const narrow = window.matchMedia("(max-width: 840px)").matches;
    preparation.current?.scrollIntoView({ block: narrow ? "start" : "nearest" });
  }, [lastImport]);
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

  function recommendCareers() {
    void run(recommending, async (signal) => {
      const result = await jobRequest<{ choices: Career[] }>("/careers", target, signal);
      if (!signal.aborted) setCareers(result.choices);
    });
  }

  function importCareer(career: Career) {
    const base = undoImport(target, careerImport);
    const filled = fillTarget(base, career);
    setTarget(filled);
    setCareerImport({ base, filled, message: `已填入「${career.position}」的推荐信息。可继续修改。` });
    setError("");
    setNotice("");
    setCareerPickerOpen(false);
  }

  function undoLastImport() {
    setTarget(undoImport(target, lastImport));
    if (careerImport) setCareerImport(null);
    else setResumeImport(null);
  }

  function applyResume(values: JobTarget, truncated: boolean, prefix = "") {
    const count = Object.values(values).filter(Boolean).length;
    if (!count) {
      setNotice(prefix + "未识别出可填写的求职信息，请补充简历内容。");
      return;
    }
    const base = undoImport(undoImport(target, careerImport), resumeImport);
    const filled = fillTarget(base, values);
    const message = prefix + `已自动填入 ${count} 项。` + (truncated ? "仅识别了部分正文，请核对。" : "")
      + (filled.position ? "可继续修改。" : "请补充意向岗位。");
    setTarget(filled);
    setCareerImport(null);
    setResumeImport({ base, filled, message });
  }

  function importSaved(resume: SavedResume) {
    setCabinetOpen(false);
    void run(recognizing, async (signal) => {
      const result = await readInterviewResume(resume, signal);
      if (signal.aborted) return;
      applyResume(result.target, result.truncated, result.offline ? "识别服务暂不可用，已使用本地信息。" : "");
    });
  }

  function importResume(file: File) {
    void run(recognizing, async (signal) => {
      if (file.size > 8 * 1024 * 1024) throw new Error("请选择 8 MB 以内的简历。");
      const imported = await recognizeResume(file, signal);
      if (signal.aborted) return;
      const values = resumeTarget(imported);
      saveResumes([{ ...imported, target: values, id: crypto.randomUUID() }, ...readResumes(resumeKey)]);
      applyResume(values, imported.truncated, "简历已存入本机简历柜。");
    });
  }

  function start(event: FormEvent) {
    event.preventDefault();
    if (busy || !target.position.trim()) return;
    setInSession(true);
  }

  return (
    <main className="workspace interview-workspace">
      <WorkspaceHeader title="模拟面试智能体" description={inSession ? target.position : "按意向岗位练习面试，听题后录音作答，结束后查看逐题反馈。"}
        tone="study" actions={inSession
          ? <button className="secondary" type="button" onClick={() => setInSession(false)}>返回面试准备</button>
          : <Link to={careerToolsPath} className="secondary workspace-hero-link">返回智能体工具</Link>} />
      {inSession ? <InterviewSession target={target} onSessionExpired={onSessionExpired} /> : (
        <div className="interview-setup">
          <section ref={preparation} className="card interview-panel">
            <h2>岗位准备</h2>
            {lastImport && <div className="interview-import-result" role="status">
              <span>{lastImport.message}</span>
              <button type="button" className="text-button" disabled={!!busy} onClick={undoLastImport}>撤销填入</button>
            </div>}
            <form onSubmit={start}>
              <div className="interview-fields">
                {fields.map(({ key, label, placeholder }) => (
                  <label key={key} className="input-group">{label}{key === "position" && "（必填）"}
                    <input readOnly={busy === recognizing} value={target[key]} required={key === "position"} maxLength={100} placeholder={placeholder}
                      onChange={(event) => setTarget({ ...target, [key]: event.target.value })} />
                  </label>
                ))}
                <label className="input-group interview-full-field">项目或实习经历
                  <textarea readOnly={busy === recognizing} value={target.experience} rows={4} maxLength={1000} placeholder="简述你做过的事、负责的部分和成果"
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
              <p className="profile-muted">结合学习画像推荐岗位，选中后自动填表。</p>
              <button type="button" className="primary" aria-haspopup="dialog" disabled={busy === recognizing}
                onClick={() => {
                  setError("");
                  setCareerPickerOpen(true);
                  if (!careers.length && !busy) recommendCareers();
                }}>根据画像推荐</button>
            </section>
            <section className="card interview-panel interview-tool-panel">
              <h2>我的简历</h2>
              <p className="profile-muted">从<Link to={resumeAgentPath}>简历修改智能体</Link>保存的简历中选择，或上传 PDF、DOCX、TXT，自动填写岗位信息。</p>
              <input ref={upload} type="file" accept=".pdf,.docx,.txt" hidden onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                event.currentTarget.value = "";
                if (file) importResume(file);
              }} />
              <div className="interview-resume-actions">
                <button type="button" className="primary" aria-haspopup="dialog" disabled={!!busy} onClick={() => setCabinetOpen(true)}>
                  <FolderIcon />打开简历柜<span>{resumes.length}</span>
                </button>
                <button type="button" className="secondary" disabled={!!busy} onClick={() => upload.current?.click()}>上传新简历</button>
              </div>
              {busy === recognizing && <p className="profile-muted" role="status">{busy}</p>}
            </section>
          </aside>
          {careerPickerOpen && <InterviewCareerPicker careers={careers} loading={busy === recommending} error={error}
            onClose={() => setCareerPickerOpen(false)} onRefresh={recommendCareers} onImport={importCareer} />}
          {cabinetOpen && <ResumeCabinet resumes={resumes} onClose={() => setCabinetOpen(false)}
            onImport={importSaved} onUpload={() => { setCabinetOpen(false); upload.current?.click(); }}
            onDelete={(resume) => saveResumes(readResumes(resumeKey).filter((item) => item.id !== resume.id))} />}
          {notice && <p className="profile-muted interview-status" role="status">{notice}</p>}
          {error && !careerPickerOpen && <p className="error interview-status" role="alert">{error}</p>}
        </div>
      )}
    </main>
  );
}
