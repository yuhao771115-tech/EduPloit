import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ProfilePage } from "./ProfilePage";
import type { AcademicBackground, InterviewAnswers, InterviewProfile, ProfileDimension } from "./ProfilePage";

type Question = {
  id: string;
  dimension: ProfileDimension;
  message: string;
  prompt: string;
  options: { id: string; label: string }[];
  multiple: boolean;
};
type Turn = { question: Question; selected: string[]; text: string; skipped: boolean };
type Session = {
  id: string;
  question: Question | null;
  history: Turn[];
  max_turns: number;
  profile: InterviewProfile | null;
};

const api = "/api/profile-demo/sessions";
const assistantName = "AI学业助手";

async function requestSession(path: string, body?: object, method = "POST"): Promise<Session> {
  const response = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    const detail = typeof data?.detail === "string"
      ? data.detail.replace(/\bQwen\b/gi, assistantName).replaceAll("百炼", "模型服务")
      : "服务暂不可用，请检查后端并重试。";
    throw new Error(detail);
  }
  return data;
}

function AssistantTurn({ question }: { question: Question }) {
  return (
    <div className="message assistant-message">
      <div className="speaker">{assistantName}</div>
      {question.message && <p>{question.message}</p>}
      <p className="prompt">{question.prompt}</p>
    </div>
  );
}

export function ProfileDemo() {
  const [session, setSession] = useState<Session | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState("");
  const busyRef = useRef(false);
  const transcriptEnd = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");
  const [showInterview, setShowInterview] = useState(false);

  const question = session?.question;
  const profile = session?.profile;
  const showingProfile = Boolean(profile && !showInterview);
  const answeredTurns = session?.history.filter((turn) => !turn.skipped).length ?? 0;
  const answers: InterviewAnswers = {};
  for (const { question: turnQuestion, skipped } of session?.history ?? []) {
    answers[turnQuestion.dimension] = skipped ? "skipped" : "answered";
  }

  useEffect(() => {
    if (showingProfile) window.scrollTo(0, 0);
  }, [showingProfile]);

  useEffect(() => {
    if (!showingProfile) transcriptEnd.current?.scrollIntoView({ block: "nearest" });
  }, [session, showingProfile]);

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
      setError(reason instanceof Error ? reason.message : "请求未完成，请重试。");
      return false;
    } finally {
      busyRef.current = false;
      setBusy("");
    }
  }

  function start() {
    void run("正在生成开场问题…", async () => {
      const previous = session?.id;
      setSession(await requestSession(api));
      clearInput();
      setShowInterview(false);
      if (previous) void fetch(api + "/" + previous, { method: "DELETE" }).catch(() => undefined);
    });
  }

  function send(skip = false) {
    if (!question || !session) return;
    void run("正在处理这一轮…", async () => {
      setSession(await requestSession(api + "/" + session.id + "/answers", {
        question_id: question.id,
        option_ids: skip ? [] : selected,
        text: skip ? "" : answer.trim(),
        skip,
      }));
      clearInput();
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
      setSession(await requestSession(api + "/" + session.id + "/finish"));
      clearInput();
    });
  }

  async function saveBackground(background: AcademicBackground) {
    if (!session) return false;
    return run("正在保存学业背景…", async () => {
      const updated = await requestSession(api + "/" + session.id + "/profile/academic-background", background, "PUT");
      setSession(updated);
    });
  }

  return (
    <>
      <header className="topbar">
        <div className="brand"><span className="mark" aria-hidden="true">E</span> EduPloit</div>
        {session && (
          <div className="topbar-actions">
            {profile && (
              <button type="button" className="secondary" onClick={() => setShowInterview(!showInterview)} disabled={!!busy}>
                {showingProfile ? "查看建档对话" : "查看画像"}
              </button>
            )}
            <button type="button" className="secondary" onClick={start} disabled={!!busy}>
              {profile && busy ? busy : "重新测试"}
            </button>
          </div>
        )}
      </header>
      {profile && showingProfile ? (
        <ProfilePage
          key={session?.id}
          profile={profile}
          answers={answers}
          answeredTurns={answeredTurns}
          error={error}
          busy={Boolean(busy)}
          onSaveBackground={saveBackground}
        />
      ) : <main className="workspace">
        <div className="intro">
          <h1>初始学习画像</h1>
          <p>和{assistantName}聊聊你在不同课程中的基础、近期目标和学习习惯。</p>
        </div>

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
                <div className="transcript">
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
                  {profile && <div className="message assistant-message">画像已生成，可以点击页面上方的「查看画像」。</div>}
                  <div ref={transcriptEnd} />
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
    </>
  );
}
