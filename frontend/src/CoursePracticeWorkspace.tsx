import { useEffect, useId, useState } from "react";
import { DemoApiError, demoRequest } from "./demoApi";
import { FilePicker } from "./FilePicker";
import { HistoryDeleteButton, useHistoryDeletion } from "./HistoryDelete";
import { WorkspaceHeader } from "./WorkspaceHeader";
import "./coursePractice.css";

const endpoint = "/course-practice/sets";
type Summary = { id: string; title: string; question_count: number; submitted: boolean; created_at: string };
type Question = { id: string; prompt: string; kind: "single" | "boolean" | "sequence" | "integer" | "short"; options: string[];
  module: string; skill: string; difficulty: string; points: number };
type Criterion = { criterion: string; score: number; feedback: string };
type Mark = { id: string; answer: string | null; correct: string; passed: boolean; independent: boolean;
  explanation: string; error: string | null; source: string; source_url?: string | null;
  score?: number; points?: number; criteria?: Criterion[] };
type Result = { score: number; total: number; items: Mark[]; review_skills: string[];
  modules: Record<string, { correct: number; total: number; score?: number; points?: number }> };
type Transcript = { status: "readable" | "partial"; text: string };
type PracticeSet = Summary & { course: string; plan: { reason: string; count: number; untested_modules: string[];
  untested_skills: string[] };
  questions: Question[]; draft: Record<string, string>; hints: Record<string, string>; result: Result | null };
type StartResponse = { set: PracticeSet } | { clarification: string; choices: string[] };
type SessionProps = { onSessionExpired: () => void };

function reportError(reason: unknown, onSessionExpired: () => void) {
  if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
  return reason instanceof DemoApiError ? reason.message : "请求失败，请重试。";
}

function showAnswer(question: Question, answer: string) {
  return question.options.length ? question.options[Number(answer)] : answer;
}

function AnswerSheet({ initial, onSessionExpired, onSubmitted }: SessionProps & {
  initial: PracticeSet; onSubmitted?: () => void;
}) {
  const [sheet, setSheet] = useState(initial);
  const [answers, setAnswers] = useState(initial.draft);
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [photoFeedback, setPhotoFeedback] = useState<Record<string, { text: string; error?: boolean }>>({});
  const [submitId] = useState(() => crypto.randomUUID());
  const group = useId();
  const path = `${endpoint}/${encodeURIComponent(sheet.id)}`;

  async function action(label: string, run: () => Promise<void>) {
    if (busy) return;
    setBusy(label);
    setMessage("");
    setError("");
    try { await run(); }
    catch (reason) { setError(reportError(reason, onSessionExpired)); }
    finally { setBusy(""); }
  }

  function recognizeImage(question: Question, file: File) {
    const update = (text: string, error = false) =>
      setPhotoFeedback((current) => ({ ...current, [question.id]: { text, error } }));
    if (file.size > 8 * 1024 * 1024) {
      update("请上传不超过 8 MB 的图片。", true);
      return;
    }
    void action(`image-${question.id}`, async () => {
      update("正在识别手写内容…");
      try {
        const form = new FormData();
        form.append("image", file);
        const result = await demoRequest<Transcript>(`${path}/items/${encodeURIComponent(question.id)}/image`, "POST", form);
        const previous = answers[question.id]?.trim();
        const next = [previous, result.text.trim()].filter(Boolean).join("\n");
        if (next.length > 2500) {
          update("加入识别内容后超过 2500 字，请精简现有答案后重试。", true);
          return;
        }
        setAnswers((current) => ({ ...current, [question.id]: next }));
        update(result.status === "partial" ? "只识别出部分内容，请校对「无法辨认」标记。" : "已填入识别文字，请核对后提交。");
      } catch (reason) {
        update(reportError(reason, onSessionExpired), true);
      }
    });
  }

  return <div className="practice-sheet">
    <header>
      <h2>{sheet.title}</h2>
      <p>{sheet.question_count} 题 · {sheet.plan.reason}</p>
      {sheet.question_count < sheet.plan.count && <p>本轮有 {sheet.question_count} 道符合范围的题目。</p>}
      {sheet.plan.untested_modules.length > 0 &&
        <p>本轮未覆盖的模块 · {sheet.plan.untested_modules.join("、")}</p>}
    </header>
    {sheet.result && <section className="practice-result" aria-label="答题结果">
      <h3>得分 {sheet.result.score} / {sheet.result.total}</h3>
      <ul className="practice-module-scores">
        {Object.entries(sheet.result.modules).map(([module, score]) =>
          <li key={module}>{module} {score.score ?? score.correct}/{score.points ?? score.total}</li>)}
      </ul>
      {sheet.result.review_skills.length > 0 && <p>建议复习 · {sheet.result.review_skills.join("、")}</p>}
      {sheet.plan.untested_skills.length > 0 && <details>
        <summary>本轮未测知识点</summary>
        <p>{sheet.plan.untested_skills.join("、")}</p>
      </details>}
      <p>{sheet.result.items.filter((item) => item.independent).length} 道题计入独立作答证据</p>
    </section>}
    <form onSubmit={(event) => {
      event.preventDefault();
      void action("submit", async () => {
        const next = await demoRequest<PracticeSet>(`${path}/submit`, "POST", { answers, request_id: submitId });
        setSheet(next);
        onSubmitted?.();
      });
    }}>
      <ol className="practice-questions">
        {sheet.questions.map((question) => {
          const mark = sheet.result?.items.find((item) => item.id === question.id);
          const outcome = mark && (mark.answer === null ? "unanswered" : mark.passed ? "correct"
            : (mark.score ?? 0) > 0 ? "partial" : "incorrect");
          const isInteger = question.kind === "integer";
          const isShort = question.kind === "short";
          const feedback = photoFeedback[question.id];
          const name = `${group}-${question.id}`;
          return <li key={question.id} className="practice-question" data-outcome={outcome}>
            <p className="practice-skill">{question.skill} · {question.difficulty}{isShort && ` · 简答题 · ${question.points} 分`}</p>
            <fieldset disabled={Boolean(sheet.result) || Boolean(busy)}>
              <legend>{question.prompt}</legend>
              {isShort ? <>
                <textarea aria-label="简答内容" rows={5} maxLength={2500}
                  value={mark ? mark.answer ?? "" : answers[question.id] ?? ""}
                  placeholder="请写出结论和关键推导" onChange={(event) =>
                    setAnswers((current) => ({ ...current, [question.id]: event.target.value }))} />
                {!mark && <div className="practice-photo">
                  <label htmlFor={`${name}-photo`}>上传手写答案</label>
                  <FilePicker id={`${name}-photo`} chooseLabel="选择图片" accept=".png,.jpg,.jpeg,.webp" onChange={(event) => {
                    const file = event.target.files?.[0];
                    event.target.value = "";
                    if (file) recognizeImage(question, file);
                  }} />
                  <small>PNG、JPG 或 WebP，单张最大 8 MB。识别文字会加入答案，可继续编辑。</small>
                  {feedback && <p className={feedback.error ? "error" : ""} role={feedback.error ? "alert" : "status"}>{feedback.text}</p>}
                </div>}
              </> : question.options.length === 0
                ? <input aria-label={isInteger ? "整数答案" : "遍历序列"}
                    inputMode={isInteger ? "numeric" : "text"} value={mark?.answer ?? (mark ? "" : answers[question.id] ?? "")}
                    maxLength={200} placeholder={isInteger ? "请输入整数" : "例如 A B C"} onChange={(event) =>
                      setAnswers((current) => ({ ...current, [question.id]: event.target.value }))} />
                : question.options.map((option, index) =>
                  <label key={option} className="practice-option">
                    <input type="radio" name={name} value={index}
                      checked={(mark ? mark.answer : answers[question.id]) === String(index)}
                      onChange={() => setAnswers((current) => ({ ...current, [question.id]: String(index) }))} />
                    <span>{option}</span>
                  </label>)}
            </fieldset>
            {!mark && (sheet.hints[question.id] ? <p className="practice-hint">{sheet.hints[question.id]}</p>
              : <button className="text-button" type="button" disabled={Boolean(busy)}
                onClick={() => void action("hint", async () => {
                  const data = await demoRequest<{ hint: string; submitted: boolean }>(
                    `${path}/items/${encodeURIComponent(question.id)}/hint`, "POST");
                  if (data.submitted) {
                    setSheet(await demoRequest<PracticeSet>(path));
                    onSubmitted?.();
                  } else {
                    setSheet((current) => ({ ...current, hints: { ...current.hints, [question.id]: data.hint } }));
                  }
                })}>查看提示</button>)}
            {mark && <div className="practice-mark">
              <strong className="practice-outcome">
                {outcome === "unanswered" ? "未作答" : outcome === "correct" ? "✓ 正确"
                  : outcome === "partial" ? "部分得分" : "× 错误"}
                {isShort && ` · ${mark.score ?? 0}/${mark.points ?? question.points} 分`}
              </strong>
              {mark.criteria && mark.criteria.length > 0 && <ul className="practice-criteria">
                {mark.criteria.map((item) => <li key={item.criterion}>
                  <strong>{item.score}/1 · {item.criterion}</strong>
                  <p>{item.feedback}</p>
                </li>)}
              </ul>}
              <p>{isShort ? "参考答案" : "标准答案"} · {showAnswer(question, mark.correct)}</p>
              {mark.error && <p>{mark.error}</p>}
              <p>{mark.explanation}</p>
              <small>{mark.source_url ? <a href={mark.source_url} target="_blank" rel="noreferrer">{mark.source}</a> : mark.source}</small>
            </div>}
          </li>;
        })}
      </ol>
      {error && <p className="error" role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      {!sheet.result && <div className="practice-actions">
        <button className="secondary" type="button" disabled={Boolean(busy)} onClick={() => void action("draft", async () => {
          const next = await demoRequest<PracticeSet>(`${path}/draft`, "PUT", { answers });
          if (next.result) {
            setSheet(next);
            onSubmitted?.();
          } else setMessage("草稿已保存。");
        })}>{busy === "draft" ? "正在保存…" : "保存草稿"}</button>
        <button className="primary" type="submit" disabled={Boolean(busy) || !Object.values(answers).some((answer) => answer.trim())}>
          {busy === "submit" ? "正在判分…" : "提交答卷"}
        </button>
      </div>}
    </form>
  </div>;
}

export function EmbeddedCoursePractice({ setId, onSessionExpired, onSubmitted }: SessionProps & {
  setId: string; onSubmitted: () => void;
}) {
  const [sheet, setSheet] = useState<PracticeSet | null>(null);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void demoRequest<PracticeSet>(`${endpoint}/${encodeURIComponent(setId)}`, "GET", undefined, controller.signal)
      .then(setSheet).catch((reason) => {
        if (!controller.signal.aborted) setError(reportError(reason, onSessionExpired));
      });
    return () => controller.abort();
  }, [setId, onSessionExpired, reload]);
  if (error) return <div className="practice-sheet"><p className="error" role="alert">{error}</p>
    <button className="secondary" type="button" onClick={() => { setError(""); setReload((current) => current + 1); }}>重试</button>
  </div>;
  return sheet ? <AnswerSheet key={sheet.id} initial={sheet} onSessionExpired={onSessionExpired} onSubmitted={onSubmitted} />
    : <p className="practice-sheet" role="status">正在打开题单…</p>;
}

export function CoursePracticeWorkspace({ onSessionExpired }: SessionProps) {
  const [demand, setDemand] = useState("");
  const [sheet, setSheet] = useState<PracticeSet | null>(null);
  const [history, setHistory] = useState<Summary[]>([]);
  const [clarification, setClarification] = useState<{ clarification: string; choices: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [request, setRequest] = useState<{ key: string; id: string } | null>(null);
  const deletion = useHistoryDeletion(onSessionExpired);
  const locked = busy || deletion.deleting;

  useEffect(() => {
    const controller = new AbortController();
    void demoRequest<Summary[]>(endpoint, "GET", undefined, controller.signal).then(setHistory).catch((reason) => {
      if (!controller.signal.aborted) setError(reportError(reason, onSessionExpired));
    });
    return () => controller.abort();
  }, [onSessionExpired]);

  async function open(value: string, previousId?: string, historyId?: string) {
    if (locked || !value.trim()) return;
    setBusy(true);
    setClarification(null);
    setError("");
    try {
      if (historyId) {
        setSheet(await demoRequest<PracticeSet>(`${endpoint}/${encodeURIComponent(historyId)}`));
        return;
      }
      const key = JSON.stringify([value, previousId]);
      const id = request?.key === key ? request.id : crypto.randomUUID();
      setRequest({ key, id });
      const response = await demoRequest<StartResponse>(endpoint, "POST", { request_id: id, demand: value, previous_id: previousId });
      setRequest(null);
      if ("set" in response) {
        const next = response.set;
        setSheet(next);
        setHistory((current) => [next, ...current.filter((item) => item.id !== next.id)].slice(0, 30));
      } else setClarification(response);
    } catch (reason) {
      setError(reportError(reason, onSessionExpired));
    } finally { setBusy(false); }
  }

  function deleteSheet(id: string) {
    void deletion.remove(`${endpoint}/${encodeURIComponent(id)}`, () => {
      setHistory((items) => items.filter((item) => item.id !== id));
      setSheet((current) => current?.id === id ? null : current);
      setRequest(null);
    });
  }

  return <main className="workspace practice-workspace">
    <WorkspaceHeader title="课程题目训练智能体" tone="study"
      description="按整门课或章节生成题单，在线作答并查看解析。" />
    <div className="practice-layout">
      <section className="practice-panel">
        <form className="practice-request" onSubmit={(event) => { event.preventDefault(); void open(demand); }}>
          <label htmlFor="practice-demand">训练需求</label>
          <input id="practice-demand" value={demand} maxLength={240} onChange={(event) => setDemand(event.target.value)}
            placeholder="例如：我要训练数据结构，或给我 6 道 TCP 练习" />
          <button type="submit" className="primary" disabled={locked || !demand.trim()}>{busy ? "正在加载…" : "生成题单"}</button>
        </form>
        {error && <p className="error" role="alert">{error}</p>}
        {clarification && <div className="practice-clarification">
          <p role="status">{clarification.clarification}</p>
          {clarification.choices.map((choice) => <button type="button" className="secondary" key={choice}
            disabled={locked} onClick={() => { setDemand(choice); void open(choice); }}>{choice}</button>)}
        </div>}
        {sheet && <>
          <AnswerSheet key={sheet.id} initial={sheet} onSessionExpired={onSessionExpired}
            onSubmitted={() => setHistory((current) => current.map((item) => item.id === sheet.id ? { ...item, submitted: true } : item))} />
          {history.find((item) => item.id === sheet.id)?.submitted &&
            <button type="button" className="secondary practice-next" disabled={locked}
              onClick={() => void open(sheet.title, sheet.id)}>生成下一轮题单</button>}
        </>}
      </section>
      <aside className="practice-panel practice-history">
        <h2>训练历史</h2>
        {deletion.error && <p className="error" role="alert">{deletion.error}</p>}
        {!history.length && <p>还没有训练记录。</p>}
        <ul>{history.map((item) => <li className="history-row" key={item.id}>
          <div>
            <button type="button" className="text-button" disabled={locked}
              aria-current={sheet?.id === item.id ? "true" : undefined}
              onClick={() => void open(item.title, undefined, item.id)}>{item.title}</button>
            <small>{item.question_count} 题 · {item.submitted ? "已提交" : "待作答"} · {new Date(item.created_at).toLocaleString("zh-CN")}</small>
          </div>
          <HistoryDeleteButton title={item.title} disabled={locked} onDelete={() => deleteSheet(item.id)} />
        </li>)}</ul>
      </aside>
    </div>
  </main>;
}
