import { lazy, Suspense, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, Navigate, NavLink, useLocation, useNavigate } from "react-router";
import { assistantName, DemoApiError, demoRequest } from "./demoApi";
import type { DemoAccount, Interview, Question } from "./demoApi";
import { ProfilePage } from "./ProfilePage";
import type { AcademicBackground, FeedbackPreference, InterviewAnswers } from "./ProfilePage";
import { AgentToolsPage, algorithmPath, coursePracticePath, diagramPath, englishPath, imagePath, knowledgeGraphPath, lessonVideoPath, presentationPath, tutorPath, videoPath } from "./WorkspacePages";
import { AlgorithmWorkspace } from "./AlgorithmWorkspace";
import { CoursePracticeWorkspace } from "./CoursePracticeWorkspace";
import { ChatWorkspace } from "./ChatWorkspace";
import { CustomAgentPages } from "./CustomAgentPages";
import { customAgentsPath } from "./customAgents";
import { MediaWorkspace } from "./MediaWorkspace";
import { LessonVideoWorkspace } from "./LessonVideoWorkspace";
import { PlanNotifications } from "./PlanNotifications";
import { PlanPage } from "./PlanPage";
import { planPath } from "./planChecklist";
import { PresentationAgent } from "./PresentationAgent";
import { recommendationPath, ResourceRecommendationsPage } from "./ResourceRecommendationsPage";
import { WorkspaceHeader } from "./WorkspaceHeader";
import { careerToolsPath, interviewPracticePath, jobInterviewPath, resumeAgentPath } from "./jobInterview";
import "./planChecklist.css";

const DiagramWorkspace = lazy(() => import("./DiagramWorkspace").then((module) => ({ default: module.DiagramWorkspace })));
const KnowledgeGraphWorkspace = lazy(() => import("./KnowledgeGraphWorkspace").then((module) => ({ default: module.KnowledgeGraphWorkspace })));
const JobInterviewWorkspace = lazy(() => import("./JobInterviewWorkspace").then((module) => ({ default: module.JobInterviewWorkspace })));
const ResumeWorkspace = lazy(() => import("./ResumeWorkspace").then((module) => ({ default: module.ResumeWorkspace })));
const InterviewPracticeWorkspace = lazy(() => import("./InterviewPracticeWorkspace").then((module) => ({ default: module.InterviewPracticeWorkspace })));

const sections = [
  { path: "/profile", label: "个人信息", mark: "◉" },
  { path: "/learning", label: "多模态资源学习", mark: "▤" },
  { path: recommendationPath, label: "个性化资源推送", mark: "✦" },
  { path: planPath, label: "计划清单", mark: "▦" },
  { path: "/agents", label: "智能体工具", mark: "◇" },
];

const legacyInterviewRoutes = new Map([
  ["/interviews", careerToolsPath],
  ["/interview", jobInterviewPath],
  ["/interviews/mock", jobInterviewPath],
  ["/interviews/resume", resumeAgentPath],
  ["/interviews/practice", interviewPracticePath],
]);

function AssistantTurn({ question }: { question: Question }) {
  return (
    <div className="message assistant-message">
      <div className="speaker">{assistantName}</div>
      {question.message && <p>{question.message}</p>}
      <p className="prompt">{question.prompt}</p>
    </div>
  );
}

export function ProfileDemo({ account, onSignOut, onSessionExpired }: {
  account: DemoAccount;
  onSignOut: () => Promise<void>;
  onSessionExpired: () => void;
}) {
  const navigate = useNavigate();
  const { pathname, hash } = useLocation();
  const [session, setSession] = useState(account.interview);
  const [selected, setSelected] = useState<string[]>([]);
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState("");
  const busyRef = useRef(false);
  const transcript = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");
  const [planRevision, setPlanRevision] = useState(0);

  const question = session?.question;
  const profile = session?.profile;
  const showingProfile = Boolean(profile && pathname === "/profile");
  const answeredTurns = session?.history.filter((turn) => !turn.skipped).length ?? 0;
  const answers: InterviewAnswers = {};
  for (const { question: turnQuestion, skipped } of session?.history ?? []) {
    answers[turnQuestion.dimension] = skipped ? "skipped" : "answered";
  }

  useEffect(() => {
    const target = hash ? document.getElementById(hash.slice(1)) : null;
    if (target) target.scrollIntoView({ block: "start" });
    else window.scrollTo(0, 0);
  }, [pathname, hash]);

  useEffect(() => {
    if (pathname !== "/profile") return;
    const controller = new AbortController();
    void demoRequest<DemoAccount>("/me", "GET", undefined, controller.signal).then((result) => {
      if (!controller.signal.aborted) setSession((current) => current === session ? result.interview : current);
    }).catch((reason) => {
      if (!controller.signal.aborted && reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
    });
    return () => controller.abort();
  }, [pathname, onSessionExpired]);

  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight;
  }, [session, pathname]);

  function clearInput() {
    setSelected([]);
    setAnswer("");
  }

  async function run(status: string, action: () => Promise<void>) {
    if (busyRef.current) return false;
    busyRef.current = true;
    setBusy(status);
    setError("");
    try {
      await action();
      return true;
    } catch (reason) {
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      setError(reason instanceof Error ? reason.message : "请求未完成，请重试。");
      return false;
    } finally {
      busyRef.current = false;
      setBusy("");
    }
  }

  function start() {
    void run("正在生成开场问题…", async () => {
      receiveInterview(await demoRequest<Interview>("/onboarding", "POST"));
    });
  }

  function receiveInterview(updated: Interview) {
    setSession(updated);
    clearInput();
    if (updated.profile) navigate("/profile", { replace: true });
  }

  function send(skip = false) {
    if (!question || !session) return;
    void run("正在处理这一轮…", async () => {
      receiveInterview(await demoRequest<Interview>(`/sessions/${session.id}/answers`, "POST", {
        question_id: question.id,
        option_ids: skip ? [] : selected,
        text: skip ? "" : answer.trim(),
        skip,
      }));
    });
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    send();
  }

  function choose(id: string) {
    setSelected((current) => {
      if (current.includes(id)) return current.filter((item) => item !== id);
      return question?.multiple ? [...current, id] : [id];
    });
  }

  function finish() {
    if (!session) return;
    void run("正在生成学习画像…", async () => {
      receiveInterview(await demoRequest<Interview>(`/sessions/${session.id}/finish`, "POST"));
    });
  }

  async function saveBackground(background: AcademicBackground) {
    if (!session) return false;
    return run("正在保存学业背景…", async () => {
      setSession(await demoRequest<Interview>(`/sessions/${session.id}/profile/academic-background`, "PUT", background));
    });
  }

  async function saveFeedback(preference: FeedbackPreference | null) {
    if (!session) return false;
    return run("正在保存反馈偏好…", async () => {
      setSession(await demoRequest<Interview>(`/sessions/${session.id}/profile/feedback-preference`, "PUT", { preference }));
    });
  }

  const isOnboarding = pathname === "/onboarding";
  const isCustomAgent = pathname === customAgentsPath || pathname.startsWith(`${customAgentsPath}/`);
  const interviewRedirect = legacyInterviewRoutes.get(pathname);
  if (interviewRedirect) return <Navigate replace to={interviewRedirect} />;

  const inInterviewTools = [jobInterviewPath, resumeAgentPath, interviewPracticePath].includes(pathname);
  if (!profile && !isOnboarding && pathname !== coursePracticePath && pathname !== "/agents" && !inInterviewTools) {
    return <Navigate replace to="/onboarding" />;
  }
  if (profile && !isOnboarding && !isCustomAgent && !inInterviewTools && ![tutorPath, englishPath, algorithmPath, coursePracticePath, presentationPath, imagePath, diagramPath, videoPath, lessonVideoPath, knowledgeGraphPath].includes(pathname)
    && !sections.some(({ path }) => path === pathname)) {
    return <Navigate replace to="/profile" />;
  }

  return (
    <div className="app-shell">
      <aside className="workspace-sidebar">
        <div className="workspace-brand-bar">
          <div className="brand"><span className="mark" aria-hidden="true">E</span> EduPloit</div>
          {profile && <PlanNotifications revision={planRevision} onSessionExpired={onSessionExpired} />}
        </div>
        <nav className="workspace-nav" aria-label="主导航">
          {sections.map(({ path, label, mark }) => profile || path === "/agents" ? (
            <NavLink key={path} to={path} className={`workspace-link${isOnboarding && path === "/profile" ? " active" : ""}`}>
              <span aria-hidden="true">{mark}</span>{label}
            </NavLink>
          ) : (
            <span key={path} className="workspace-link" aria-disabled="true"><span aria-hidden="true">{mark}</span>{label}</span>
          ))}
        </nav>
        <div className="workspace-account">
          <span className="account-avatar" aria-hidden="true">{Array.from(account.username)[0].toUpperCase()}</span>
          <strong>{account.username}</strong>
          <button className="text-button" type="button" disabled={!!busy} onClick={() => void run("正在退出…", onSignOut)}>退出</button>
        </div>
      </aside>
      <div className="workspace-content">
      {error && !isOnboarding && !showingProfile && <p className="workspace-error error" role="alert">{error}</p>}
      {pathname === "/learning" && <ChatWorkspace key="study" mode="study" onSessionExpired={onSessionExpired} />}
      {pathname === recommendationPath && <ResourceRecommendationsPage onSessionExpired={onSessionExpired} />}
      {pathname === interviewPracticePath && <Suspense fallback={<p className="workspace profile-muted" role="status">正在加载面试题目练习…</p>}>
        <InterviewPracticeWorkspace username={account.username} onSessionExpired={onSessionExpired} />
      </Suspense>}
      {pathname === jobInterviewPath && <Suspense fallback={<p className="workspace profile-muted" role="status">正在加载模拟面试智能体…</p>}>
        <JobInterviewWorkspace username={account.username} major={profile?.academic_background?.major} onSessionExpired={onSessionExpired} />
      </Suspense>}
      {pathname === resumeAgentPath && <Suspense fallback={<p className="workspace profile-muted" role="status">正在加载简历修改智能体…</p>}>
        <ResumeWorkspace username={account.username} onSessionExpired={onSessionExpired} />
      </Suspense>}
      {pathname === planPath && <PlanPage taskRevision={planRevision} onSessionExpired={onSessionExpired}
        onTasksChanged={() => setPlanRevision((value) => value + 1)} />}
      {pathname === tutorPath && <ChatWorkspace key="tutor" mode="tutor" onSessionExpired={onSessionExpired} />}
      {pathname === englishPath && <ChatWorkspace key="english" mode="english" onSessionExpired={onSessionExpired} />}
      {pathname === algorithmPath && <AlgorithmWorkspace username={account.username} onSessionExpired={onSessionExpired} />}
      {pathname === coursePracticePath && <CoursePracticeWorkspace onSessionExpired={onSessionExpired} />}
      {pathname === imagePath && <MediaWorkspace key="image" kind="image" onSessionExpired={onSessionExpired} />}
      {pathname === diagramPath && <Suspense fallback={<p className="workspace profile-muted" role="status">正在加载绘图工作台…</p>}>
        <DiagramWorkspace onSessionExpired={onSessionExpired} />
      </Suspense>}
      {pathname === videoPath && <MediaWorkspace key="video" kind="video" onSessionExpired={onSessionExpired} />}
      {pathname === lessonVideoPath && <LessonVideoWorkspace onSessionExpired={onSessionExpired} />}
      {pathname === knowledgeGraphPath && <Suspense fallback={<p className="workspace profile-muted" role="status">正在加载知识图谱…</p>}>
        <KnowledgeGraphWorkspace onSessionExpired={onSessionExpired} />
      </Suspense>}
      {isCustomAgent && <CustomAgentPages onSessionExpired={onSessionExpired} />}
      {pathname === "/agents" && <AgentToolsPage onSessionExpired={onSessionExpired} />}
      {profile && <div hidden={pathname !== presentationPath}><PresentationAgent onSessionExpired={onSessionExpired} /></div>}
      {profile && showingProfile && (
        <ProfilePage
          key={session?.id}
          profile={profile}
          answers={answers}
          error={error}
          busy={Boolean(busy)}
          onSaveBackground={saveBackground}
          onSaveFeedback={saveFeedback}
          onSessionExpired={onSessionExpired}
          onProfileUpdated={() => {
            void demoRequest<DemoAccount>("/me").then((result) => setSession(result.interview)).catch((reason) => {
              if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
            });
          }}
        />
      )}
      {isOnboarding && <main className="workspace onboarding-workspace">
        <WorkspaceHeader title={profile ? "建档对话" : "初始学习画像"} tone="study"
          description={profile ? "回顾生成学习画像时记录的回答。" : `和${assistantName}聊聊你的课程基础、近期目标和学习习惯。`}
          actions={profile && <Link to="/profile" className="secondary workspace-hero-link">返回个人信息</Link>} />

        {!session && (
          <section className="card welcome">
            <h2>开始建档对话</h2>
            <p>你可以点选或用自己的话回答。想补足的课程可以选多门，也可以在后续回答里补充或更改。</p>
            {error && <p className="error" role="alert">{error}</p>}
            <button className="primary" type="button" onClick={start} disabled={!!busy}>
              {busy || "开始对话"}
            </button>
          </section>
        )}

        {session && (
          <div className="layout">
            <div className="flow">
              <section className="card chat" aria-label={`${assistantName}建档对话`}>
                <div className="transcript" ref={transcript}>
                  {session.history.map((turn) => (
                    <div className="exchange" key={turn.question.id}>
                      <AssistantTurn question={turn.question} />
                      <div className="message user-message">
                        <div className="speaker">你</div>
                        {turn.selected.length > 0 && <p>{turn.selected.join("、")}</p>}
                        {turn.text && <p>{turn.text}</p>}
                        {turn.skipped && <p>跳过这一题</p>}
                      </div>
                    </div>
                  ))}
                  {question && <AssistantTurn question={question} />}
                </div>
                {error && <p className="error" role="alert">{error}</p>}

                {question && (
                  <form className="composer" onSubmit={handleSubmit}>
                    <div className="answer-choices" role="group" aria-labelledby="answer-choices-label">
                      <p id="answer-choices-label">{question.multiple ? "你可以选择多项" : "你可以选一项"}</p>
                      <div className="answer-options">
                        {question.options.map(({ id, label }) => (
                          <button
                            type="button"
                            className="answer-option"
                            key={id}
                            disabled={!!busy}
                            aria-pressed={selected.includes(id)}
                            onClick={() => choose(id)}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                    </div>
                    <label className="input-group">
                      用自己的话回答
                      <textarea
                        rows={3}
                        maxLength={1200}
                        value={answer}
                        disabled={!!busy}
                        onChange={(event) => setAnswer(event.target.value)}
                      />
                    </label>
                    <div className="actions">
                      <button className="primary" type="submit" disabled={!!busy || (!answer.trim() && selected.length === 0)}>发送</button>
                      <button className="secondary" type="button" onClick={() => send(true)} disabled={!!busy}>跳过</button>
                      <span role="status" className="busy-status">{busy}</span>
                    </div>
                  </form>
                )}
              </section>

            </div>

            <aside className="card session-panel">
              <h2>建档进度</h2>
              <p>已回答 {answeredTurns} 轮</p>
              {question && (
                <>
                  <p>可以随时完成。本次对话最多 {session.max_turns} 轮。</p>
                  <button
                    className="secondary" type="button" onClick={finish}
                    disabled={!!busy || !session.history.length || !!answer.trim() || selected.length > 0}
                  >
                    完成并生成画像
                  </button>
                  {(answer.trim() || selected.length > 0) && <p>发送或清空当前回答后可完成建档。</p>}
                </>
              )}
            </aside>
          </div>
        )}
      </main>}
      </div>
    </div>
  );
}
