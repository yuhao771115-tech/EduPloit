import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import Markdown from "react-markdown";
import { Link, useSearchParams } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import { HistoryDeleteButton, useHistoryDeletion } from "./HistoryDelete";
import { WorkspaceHeader } from "./WorkspaceHeader";
import "./algorithmWorkspace.css";

type Language = "python" | "cpp";
type Choice = { id: string; topic: string; prompt: string; options: string[]; source_url: string };
type Problem = {
  id: string;
  title: string;
  topic: string;
  difficulty: 1 | 2 | 3;
  prompt: string;
  starter: string;
  language: Language;
  parameters: string[];
  source_url: string;
  example: { inputs: (number | number[])[]; expected: number };
};
type Result = {
  passed: number;
  total: number;
  status: "accepted" | "wrong_answer" | "invalid_code" | "runtime_error" | "limit";
  message: string;
  example_actual: number | null;
};
type Progress = { latest: Result | null; completed: boolean; assessment_recorded?: boolean };
type PracticeProblem = Problem & Progress & { reason: string };
type BankProblem = Problem & { status: Result["status"] | null };
type LearningStage = { id: string; title: string; goal: string; topics: string[]; problem_ids: string[] };
type Assessment = {
  level: string;
  score: number;
  topics: { topic: string; choice_correct: boolean | null; passed: number; total: number; mastered: boolean; accuracy: number }[];
  choices: Record<string, { selected: number; correct: number; explanation: string }>;
  coding: Record<string, Result>;
};
type Workspace = {
  language: Language;
  round: number;
  diagnostic: { choices: Choice[]; coding: Problem[] };
  assessment: Assessment | null;
  learning_plan: LearningStage[];
  problems: PracticeProblem[];
  can_reassess: boolean;
  reassessment: { round: number; diagnostic: Workspace["diagnostic"] } | null;
};
type Exchange = { question: string; answer: string };
type Drafts = Record<string, string>;

const difficulty = { 1: "基础", 2: "巩固", 3: "进阶" };
const maxCodeLength = 6000;
const languageName = { python: "Python", cpp: "C/C++" };

function algorithmUrl(language: Language, path = "") {
  return `/algorithm${path}?language=${language}`;
}

function readDrafts(key: string): Drafts {
  try {
    const value = JSON.parse(localStorage.getItem(key) ?? "{}");
    const entries = Object.entries(value ?? {}).filter((entry): entry is [string, string] => typeof entry[1] === "string");
    return Object.fromEntries(entries);
  } catch {
    return {};
  }
}

function CodeEditor({ id, language, code, onChange }: { id: string; language: Language; code: string; onChange: (code: string) => void }) {
  return <div className="algorithm-editor">
    <label htmlFor={id}>{languageName[language]} 代码</label>
    <textarea id={id} aria-describedby={`${id}-help`} value={code} maxLength={maxCodeLength} spellCheck={false}
      autoCapitalize="off" autoComplete="off" onChange={(event) => onChange(event.target.value)}
      onKeyDown={(event) => {
        if (event.key !== "Enter" || event.nativeEvent.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
        const field = event.currentTarget;
        const before = field.value.slice(0, field.selectionStart);
        const line = before.slice(before.lastIndexOf("\n") + 1);
        const indent = line.match(/^ */)?.[0] ?? "";
        const blockStart = language === "cpp" ? "{" : ":";
        const insertion = `\n${indent}${line.trimEnd().endsWith(blockStart) ? "    " : ""}`;
        const next = before + insertion + field.value.slice(field.selectionEnd);
        if (next.length > maxCodeLength) return;
        event.preventDefault();
        onChange(next);
        requestAnimationFrame(() => field.setSelectionRange(before.length + insertion.length, before.length + insertion.length));
      }} />
    <p id={`${id}-help`}>{language === "python" ? <>保留 <code>solve</code> 签名。支持列表、字典、集合、循环和简单推导式。导入和递归暂不支持。</>
      : <>保留 <code>solve</code> 签名。使用 C/C++ 共用的整数、数组和循环语法，可用 <code>sort_ints(a, a_len)</code> 排序。头文件、STL 容器和递归暂不支持。</>}</p>
  </div>;
}

function Example({ problem }: { problem: Problem }) {
  const inputs = problem.example.inputs;
  const argumentsText = inputs.flatMap((input, index) => problem.language === "cpp" && Array.isArray(input)
    ? [problem.parameters[index].slice(0, -2), String(input.length)] : [JSON.stringify(input)]).join(", ");
  const arrays = problem.language === "cpp" ? inputs.flatMap((input, index) => Array.isArray(input)
    ? [`${problem.parameters[index].slice(0, -2)} = ${JSON.stringify(input)}`] : []) : [];
  return <div className="algorithm-example">
    {arrays.length > 0 && <div><span>示例数组</span><code>{arrays.join("，")}</code></div>}
    <div><span>示例调用</span><code>solve({argumentsText})</code></div>
    <div><span>预期返回</span><code>{problem.example.expected}</code></div>
  </div>;
}

function ResultPanel({ result, title }: { result: Result; title: string }) {
  return <div className={`algorithm-result${result.status === "accepted" ? " is-passed" : ""}`}>
    <strong>{title} · {result.passed} / {result.total} 个测试用例通过</strong>
    <p>{result.message}{result.example_actual !== null && <> 公开示例返回 <code>{result.example_actual}</code>。</>}</p>
  </div>;
}

const bankStatus = {
  accepted: { tone: "passed", label: "已通过" },
  invalid_code: { tone: "compile", label: "编译或语法错误" },
  wrong_answer: { tone: "error", label: "答案错误" },
  runtime_error: { tone: "error", label: "运行错误" },
  limit: { tone: "error", label: "超出执行限制" },
};

function ProblemBank({ language, onSessionExpired }: { language: Language; onSessionExpired: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const request = useRef<AbortController>(null);
  const [problems, setProblems] = useState<BankProblem[] | null>(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");

  useEffect(() => () => request.current?.abort(), []);

  async function load() {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setProblems(null);
    setError("");
    try {
      const bank = await demoRequest<BankProblem[]>(algorithmUrl(language, "/bank"), "GET", undefined, controller.signal);
      if (!controller.signal.aborted) setProblems(bank);
    } catch (reason) {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError("无法加载题库，请重试。");
    }
  }

  const search = query.trim().toLowerCase();
  const shown = problems?.filter((problem) => `${problem.title} ${problem.topic}`.toLowerCase().includes(search));
  return <>
    <button className="secondary" type="button" aria-haspopup="dialog" onClick={() => {
      dialog.current?.showModal();
      setQuery("");
      void load();
    }}>查看题库</button>
    <dialog className="algorithm-bank" ref={dialog} aria-labelledby="algorithm-bank-title"
      onClose={() => request.current?.abort()}
      onClick={(event) => { if (event.target === event.currentTarget) dialog.current?.close(); }}>
      <div className="algorithm-bank-content">
        <header>
          <div>
            <h2 id="algorithm-bank-title">{languageName[language]} 训练题库</h2>
            <p>按最近一次判题标色</p>
          </div>
          <button className="secondary" type="button" aria-label="关闭题库" onClick={() => dialog.current?.close()}>关闭</button>
        </header>
        <div className="algorithm-bank-key" aria-label="题目状态">
          <span data-tone="passed">已通过</span>
          <span data-tone="error">答案或运行错误</span>
          <span data-tone="compile">编译或语法错误</span>
          <span>未作答</span>
        </div>
        <div className="algorithm-bank-search">
          <input type="search" value={query} onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索题目或知识点" aria-label="搜索题目或知识点" />
          {problems && <span role="status">{shown?.length} / {problems.length} 题</span>}
        </div>
        <div className="algorithm-bank-list">
          {error ? <p className="error" role="alert">{error} <button type="button" className="text-button" onClick={() => void load()}>重试</button></p>
            : !shown ? <p role="status">正在读取题库…</p>
              : shown.length === 0 && <p role="status">没有匹配的题目。</p>}
          {shown?.map((problem) => {
            const status = problem.status && bankStatus[problem.status];
            return <details key={problem.id} data-tone={status ? status.tone : undefined}>
              <summary>
                <span><strong>{problem.title}</strong><small>{problem.topic} · {difficulty[problem.difficulty]}</small></span>
                <span>{status ? status.label : "未作答"}</span>
              </summary>
              <div className="algorithm-bank-preview">
                <p>{problem.prompt}</p>
                <Example problem={problem} />
                <a className="inline-link algorithm-source" href={problem.source_url} target="_blank" rel="noreferrer">原题或参考资料 ↗</a>
              </div>
            </details>;
          })}
        </div>
      </div>
    </dialog>
  </>;
}

function Diagnostic({ data, language, drafts, saveDraft, onDone, onError, round, onBusyChange, disabled }: {
  data: Workspace["diagnostic"];
  language: Language;
  drafts: Drafts;
  saveDraft: (id: string, code: string) => void;
  onDone: (data: Workspace) => void;
  onError: (reason: unknown) => string;
  round?: number;
  onBusyChange: (busy: boolean) => void;
  disabled: boolean;
}) {
  const [choices, setChoices] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const draftPrefix = round ? `reassessment:${round}:` : "diagnostic-v2:";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || disabled || Object.keys(choices).length !== data.choices.length) return;
    setBusy(true);
    onBusyChange(true);
    setError("");
    try {
      const code = Object.fromEntries(data.coding.map((problem) => [problem.id, drafts[draftPrefix + problem.id] ?? problem.starter]));
      const endpoint = round ? `/reassessment/${round}` : "/assessment";
      onDone(await demoRequest<Workspace>(algorithmUrl(language, endpoint), "POST", { choices, code }));
    } catch (reason) {
      setError(onError(reason));
    } finally {
      setBusy(false);
      onBusyChange(false);
    }
  }

  return <form className="algorithm-diagnostic" onSubmit={(event) => void submit(event)}>
    <section className="card algorithm-card" aria-labelledby="algorithm-choices">
      <h2 id="algorithm-choices">算法知识选择题</h2>
      <div className="algorithm-choices">
        {data.choices.map((choice, index) => <fieldset key={choice.id} disabled={busy || disabled}>
          <legend>{index + 1}. {choice.prompt}</legend>
          {choice.options.map((option, optionIndex) => <label key={option}>
            <input type="radio" name={choice.id} checked={choices[choice.id] === optionIndex}
              onChange={() => setChoices((current) => ({ ...current, [choice.id]: optionIndex }))} />
            <span>{option}</span>
          </label>)}
        </fieldset>)}
      </div>
    </section>
    <section className="card algorithm-card" aria-labelledby="algorithm-coding">
      <h2 id="algorithm-coding">{round ? "代码实操" : "代码补全"}</h2>
      <div className="algorithm-diagnostic-code">
        {data.coding.map((problem) => <article key={problem.id}>
          <h3>{problem.title}</h3>
          <p>{problem.prompt}</p>
          <Example problem={problem} />
          <CodeEditor id={`code-${problem.id}`} language={language} code={drafts[draftPrefix + problem.id] ?? problem.starter}
            onChange={(code) => saveDraft(draftPrefix + problem.id, code)} />
        </article>)}
      </div>
    </section>
    <div className="algorithm-diagnostic-actions">
      {error && <p className="error" role="alert">{error}</p>}
      <div className="actions">
        <button className="primary" type="submit" disabled={busy || disabled || Object.keys(choices).length !== data.choices.length}>
          {busy ? "正在评估…" : round ? "提交评估并生成下一轮题单" : "提交测评并生成练习计划"}
        </button>
        <span className="profile-muted">{Object.keys(choices).length} / {data.choices.length} 道选择题已作答</span>
      </div>
    </div>
  </form>;
}

function AssessmentPanel({ assessment, diagnostic }: { assessment: Assessment; diagnostic: Workspace["diagnostic"] }) {
  const topics = [...assessment.topics].sort((left, right) => left.accuracy - right.accuracy);
  const priorities = topics.filter((topic) => !topic.mastered).slice(0, 3).map((topic) => topic.topic);
  return <section className="card algorithm-card algorithm-assessment" aria-labelledby="algorithm-assessment">
    <header><h2 id="algorithm-assessment">算法掌握画像</h2><strong className="algorithm-level">{assessment.level} · {assessment.score} 分</strong></header>
    <p className="algorithm-profile-summary">{priorities.length ? <>建议优先练习 <strong>{priorities.join("、")}</strong>。</>
      : "本次测到的知识点表现稳定，可以用变式题巩固。"}</p>
    <figure className="algorithm-profile-chart">
      <figcaption>本次测评各知识点得分</figcaption>
      <ul>
        {topics.map((topic) => <li key={topic.topic}>
          <strong>{topic.topic}</strong>
          <meter min={0} max={100} value={topic.accuracy} data-mastered={topic.mastered} aria-label={`${topic.topic}测评得分`} />
          <span className="algorithm-topic-value" aria-hidden="true">{topic.accuracy}%</span>
          <p>
            {topic.choice_correct !== null && <>概念题{topic.choice_correct ? "正确" : "答错"}</>}
            {topic.total > 0 && <>{topic.choice_correct !== null && " · "}代码用例 {topic.passed} / {topic.total} 通过</>}
          </p>
        </li>)}
      </ul>
      <p className="algorithm-profile-note">同时测到概念与代码的知识点按 40% 和 60% 计分，其他知识点按对应题型计分。</p>
    </figure>
    <details className="algorithm-review">
      <summary>查看测评解析</summary>
      {diagnostic.choices.map((choice) => {
        const answer = assessment.choices[choice.id];
        return <div key={choice.id}>
          <h3>{choice.prompt}</h3>
          <p>你的选择：{choice.options[answer.selected]} · 正确选项：{choice.options[answer.correct]}</p>
          <p>{answer.explanation}</p>
          <a className="inline-link algorithm-source" href={choice.source_url} target="_blank" rel="noreferrer">参考资料 ↗</a>
        </div>;
      })}
      {diagnostic.coding.map((problem) => <ResultPanel key={problem.id} title={problem.title} result={assessment.coding[problem.id]} />)}
    </details>
  </section>;
}

function LearningPlanPanel({ stages, problems, onOpen, round, canAssess, starting, error, onAssess }: {
  stages: LearningStage[];
  problems: PracticeProblem[];
  onOpen: (id: string) => void;
  round: number;
  canAssess: boolean;
  starting: boolean;
  error: string;
  onAssess: () => void;
}) {
  const problemById = new Map(problems.map((problem) => [problem.id, problem]));
  const nextStage = stages.find((stage) => stage.problem_ids.some((id) => !problemById.get(id)?.completed));
  const nextProblem = nextStage?.problem_ids.find((id) => !problemById.get(id)?.completed);

  return <section className="card algorithm-card algorithm-learning-plan" aria-labelledby="algorithm-learning-plan">
    <header>
      <div>
        <h2 id="algorithm-learning-plan">第 {round} 轮练习计划</h2>
        <p role="status">{nextStage ? <>当前阶段 · {nextStage.title}</> : problems.length ? "本轮计划已完成" : "当前题库已全部通过"}</p>
      </div>
      {nextProblem && <button className="primary" type="button" onClick={() => onOpen(nextProblem)}>练习下一题</button>}
      {canAssess && <button className="primary" type="button" disabled={starting} onClick={onAssess}>
        {starting ? "正在生成测评…" : "能力评估"}
      </button>}
    </header>
    {error && <p className="error" role="alert">{error}</p>}
    <ol className="algorithm-stages">
      {stages.map((stage) => {
        const exercises = stage.problem_ids.map((id) => problemById.get(id)).filter((problem) => problem !== undefined);
        const passed = exercises.filter((problem) => problem.completed).length;
        return <li key={stage.id} aria-current={stage.id === nextStage?.id ? "step" : undefined}>
          <div className="algorithm-stage-heading">
            <h3>{stage.title}</h3>
            <span>{passed === exercises.length ? "已完成 · " : ""}{passed} / {exercises.length} 题</span>
          </div>
          <p className="algorithm-stage-topics">{stage.topics.join(" · ")}</p>
          <p>{stage.goal}</p>
          <ul className="algorithm-stage-problems" aria-label={`${stage.title}的练习题`}>
            {exercises.map((problem) => <li key={problem.id}>
              <button className="secondary" type="button" onClick={() => onOpen(problem.id)}
                aria-label={`${problem.title}${problem.completed ? "，已通过" : ""}`}>
                {problem.completed && <span className="algorithm-stage-check" aria-hidden="true">✓ </span>}{problem.title}
              </button>
            </li>)}
          </ul>
        </li>;
      })}
    </ol>
  </section>;
}

function ProblemEditor({ problem, code, saveCode, busy, setBusy, updateProgress, onError }: {
  problem: PracticeProblem;
  code: string;
  saveCode: (code: string) => void;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  updateProgress: (progress: Progress) => void;
  onError: (reason: unknown) => string;
}) {
  const [error, setError] = useState("");
  const [assess, setAssess] = useState(false);
  const [assessmentMessage, setAssessmentMessage] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !code.trim()) return;
    setBusy(true);
    setError("");
    setAssessmentMessage("");
    try {
      const result = await demoRequest<Progress>(algorithmUrl(problem.language, `/problems/${problem.id}/submissions`), "POST", { code, assess });
      updateProgress(result);
      if (assess) setAssessmentMessage(result.assessment_recorded ? "已计入实践应用。" : "本次提交已保存为练习记录。");
    } catch (reason) {
      setError(onError(reason));
    } finally {
      setBusy(false);
    }
  }

  return <section id="algorithm-practice-editor" className="card algorithm-card algorithm-problem" aria-labelledby="algorithm-problem-title" tabIndex={0}>
    <div className="algorithm-problem-meta"><span>{problem.topic}</span><span>{difficulty[problem.difficulty]}</span></div>
    <h2 id="algorithm-problem-title">{problem.title}</h2>
    <p>{problem.prompt}</p>
    <a className="inline-link algorithm-source" href={problem.source_url} target="_blank" rel="noreferrer">原题或参考资料 ↗</a>
    <Example problem={problem} />
    <form onSubmit={(event) => void submit(event)}>
      <CodeEditor id="algorithm-practice-code" language={problem.language} code={code} onChange={saveCode} />
      {!problem.latest && <label className="algorithm-assessment-choice">
        <input type="checkbox" checked={assess} disabled={busy} onChange={(event) => setAssess(event.currentTarget.checked)} />
        将首次独立提交计入实践应用
      </label>}
      <div className="actions"><button className="primary" type="submit" disabled={busy || !code.trim()}>
        {busy ? "正在判题…" : "提交代码"}
      </button></div>
      {error && <p className="error" role="alert">{error}</p>}
      {assessmentMessage && <p className="profile-muted" role="status">{assessmentMessage}</p>}
      <div aria-live="polite">{problem.latest && <ResultPanel title="最近一次提交" result={problem.latest} />}</div>
    </form>
  </section>;
}

function Tutor({ problemId, language, code, history, pending, updateChat, clearChat, onError, disabled }: {
  problemId: string;
  language: Language;
  code: string;
  history: Exchange[];
  pending: string;
  updateChat: (pending: string, turn?: Exchange) => void;
  clearChat: () => void;
  onError: (reason: unknown) => string;
  disabled: boolean;
}) {
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const transcript = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight;
  }, [pending, history.length]);

  async function send(text = question) {
    const submitted = text.trim();
    if (!submitted || pending || disabled) return;
    setError("");
    updateChat(submitted);
    try {
      const turns = history.slice(-4).map((turn) => ({ question: turn.question, answer: turn.answer.slice(0, 1800) }));
      const { reply } = await demoRequest<{ reply: string }>(algorithmUrl(language, `/problems/${problemId}/chat`), "POST", {
        code, question: submitted, history: turns,
      });
      updateChat("", { question: submitted, answer: reply });
      setQuestion("");
    } catch (reason) {
      setError(onError(reason));
      updateChat("");
    }
  }

  return <aside className="card algorithm-card algorithm-tutor" aria-labelledby="algorithm-tutor-title">
    <h2 id="algorithm-tutor-title">算法教练</h2>
    <p>发送消息时，教练会读取编辑器中当前的代码。</p>
    {history.length > 0 && <HistoryDeleteButton title="当前题目的辅导对话" label="清除辅导对话"
      disabled={!!pending || disabled} confirmation="清除当前题目的辅导对话？"
      onDelete={() => { clearChat(); setError(""); }} />}
    <div ref={transcript} className="algorithm-turns" role="log" aria-label="算法辅导对话"
      tabIndex={history.length || pending ? 0 : undefined}>
      {history.map((turn, index) => <div className="algorithm-turn" key={index}>
        <p className="algorithm-user-turn">{turn.question}</p>
        <div className="algorithm-reply"><Markdown disallowedElements={["img"]}>{turn.answer}</Markdown></div>
      </div>)}
      {pending && <div className="algorithm-turn"><p className="algorithm-user-turn">{pending}</p><p role="status">教练正在分析…</p></div>}
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="algorithm-suggestions">
      <button className="secondary" type="button" disabled={!!pending || disabled} onClick={() => setQuestion("这道题可以从什么思路入手？请先给我提示。")}>解题思路</button>
      <button className="secondary" type="button" disabled={!!pending || disabled} onClick={() => setQuestion("请分析我当前的代码，指出可能的错误和边界情况。")}>分析错因</button>
    </div>
    <form onSubmit={(event) => { event.preventDefault(); void send(); }}>
      <label className="input-group">向教练提问
        <textarea rows={3} value={question} maxLength={1400} disabled={!!pending || disabled}
          onChange={(event) => setQuestion(event.target.value)} />
      </label>
      <button className="primary" type="submit" disabled={!!pending || disabled || !question.trim()}>发送</button>
    </form>
  </aside>;
}

type AccountProps = { username: string; onSessionExpired: () => void };

export function AlgorithmWorkspace(props: AccountProps) {
  const [params, setParams] = useSearchParams();
  const language: Language = params.get("language") === "cpp" ? "cpp" : "python";
  return <main className="workspace algorithm-workspace">
    <WorkspaceHeader title="算法练习智能体" size="compact" tone="study"
      description="按测评结果练题，提交代码并向算法教练提问。"
      actions={<>
        <ProblemBank key={language} language={language} onSessionExpired={props.onSessionExpired} />
        <Link to="/agents" className="secondary workspace-hero-link">返回智能体工具</Link>
      </>} />
    <fieldset className="algorithm-languages">
      <legend>编程语言</legend>
      {(["python", "cpp"] as const).map((option) => <label key={option}>
        <input type="radio" name="algorithm-language" checked={option === language}
          onChange={() => setParams({ language: option }, { replace: true })} />
        {languageName[option]}
      </label>)}
    </fieldset>
    <LanguageWorkspace key={language} language={language} {...props} />
  </main>;
}

function LanguageWorkspace({ language, username, onSessionExpired }: AccountProps & { language: Language }) {
  const scope = language === "python" ? username : `${username}:cpp`;
  const draftKey = `eduploit.algorithm.drafts.v1.${scope}`;
  const [drafts, setDrafts] = useState<Drafts>(() => readDrafts(draftKey));
  const [data, setData] = useState<Workspace | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [startingAssessment, setStartingAssessment] = useState(false);
  const [assessmentError, setAssessmentError] = useState("");
  const [assessing, setAssessing] = useState(false);
  const [submitting, setSubmitting] = useState<Record<string, boolean>>({});
  const [chats, setChats] = useState<Record<string, { pending: string; history: Exchange[] }>>({});
  const deletion = useHistoryDeletion(onSessionExpired);

  useEffect(() => {
    const controller = new AbortController();
    demoRequest<Workspace>(algorithmUrl(language), "GET", undefined, controller.signal).then(setData).catch((reason) => {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError(reason instanceof Error ? reason.message : "无法加载练习，请重试。");
    });
    return () => controller.abort();
  }, [language, loadAttempt, onSessionExpired]);

  useEffect(() => {
    try { localStorage.setItem(draftKey, JSON.stringify(drafts)); } catch { /* Drafts remain in memory. */ }
  }, [draftKey, drafts]);

  function saveDraft(id: string, code: string) {
    if (deletion.deleting) return;
    setDrafts((current) => ({ ...current, [id]: code }));
  }

  function actionError(reason: unknown) {
    if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
    return reason instanceof DemoApiError ? reason.message : "请求未完成，请重试。";
  }

  function openPractice(id: string) {
    setSelected(id);
    requestAnimationFrame(() => document.getElementById("algorithm-practice-editor")?.focus());
  }

  function applyAssessment(updated: Workspace) {
    setData(updated);
    setSelected(null);
    window.scrollTo(0, 0);
  }

  async function startAssessment() {
    if (startingAssessment || deletion.deleting) return;
    setStartingAssessment(true);
    setAssessmentError("");
    try {
      applyAssessment(await demoRequest<Workspace>(algorithmUrl(language, "/reassessment"), "POST"));
    } catch (reason) {
      setAssessmentError(actionError(reason));
    } finally {
      setStartingAssessment(false);
    }
  }

  function clearHistory() {
    void deletion.remove(algorithmUrl(language, "/history"), () => {
      setDrafts({});
      setChats({});
      setSubmitting({});
      setSelected(null);
      setError("");
      setAssessmentError("");
      setData(null);
      setLoadAttempt((value) => value + 1);
    });
  }

  const problem = data?.problems.find((item) => item.id === selected) ?? data?.problems[0];
  const code = problem ? drafts[problem.id] ?? problem.starter : "";
  const completed = data?.problems.filter((item) => item.completed).length ?? 0;

  return <>
    {data && (data.assessment || Object.keys(drafts).length > 0) && <div className="actions">
      <HistoryDeleteButton title={languageName[language]} label="清除练习记录"
        confirmation={`清除 ${languageName[language]} 的测评、练习进度、代码草稿和辅导对话？`}
        disabled={deletion.deleting || assessing || startingAssessment || Object.values(submitting).some(Boolean)
          || Object.values(chats).some((chat) => !!chat.pending)}
        onDelete={clearHistory} />
      {deletion.error && <p className="error" role="alert">{deletion.error}</p>}
    </div>}
    {data && !data.assessment && <p className="algorithm-assessment-intro">完成 7 道选择题和 3 道代码补全题，查看 {languageName[language]} 算法掌握画像和分阶段练习计划。</p>}
    {!data && (error ? <div><p className="error" role="alert">{error}</p>
      <button className="secondary" type="button" onClick={() => { setError(""); setLoadAttempt((value) => value + 1); }}>重新加载</button>
    </div> : <p role="status">正在加载练习…</p>)}
    {data && !data.assessment && <Diagnostic data={data.diagnostic} language={language} drafts={drafts} saveDraft={saveDraft}
      onDone={applyAssessment} onError={actionError} onBusyChange={setAssessing} disabled={deletion.deleting} />}
    {data?.reassessment && <>
      <div className="algorithm-reassessment-heading">
        <h2>第 {data.reassessment.round} 轮能力评估</h2>
        <p>完成 {data.reassessment.diagnostic.choices.length} 道选择题和 {data.reassessment.diagnostic.coding.length} 道实操题，更新画像并获得下一轮题单。</p>
      </div>
      <Diagnostic key={data.reassessment.round} data={data.reassessment.diagnostic} round={data.reassessment.round}
        language={language} drafts={drafts} saveDraft={saveDraft} onDone={applyAssessment} onError={actionError}
        onBusyChange={setAssessing} disabled={deletion.deleting} />
    </>}
    {data?.assessment && !data.reassessment && <div className="algorithm-learning-overview">
      <AssessmentPanel assessment={data.assessment} diagnostic={data.diagnostic} />
      <LearningPlanPanel stages={data.learning_plan} problems={data.problems} onOpen={openPractice}
        round={data.round} canAssess={data.can_reassess && !deletion.deleting} starting={startingAssessment}
        error={assessmentError} onAssess={() => void startAssessment()} />
    </div>}
    {data?.assessment && !data.reassessment && problem && <>
      <div className="algorithm-practice">
        <nav className="card algorithm-card algorithm-list" aria-label="个性化练习题单">
          <h2>个性化题单</h2>
          <p>已通过 {completed} / {data.problems.length} 题</p>
          <ul>{data.problems.map((item) => <li key={item.id}>
            <button type="button" aria-pressed={item.id === problem.id} onClick={() => setSelected(item.id)}>
              <strong>{item.title}</strong>
              <span>{item.completed ? "已通过" : difficulty[item.difficulty]} · {item.topic}</span>
              <small>{item.reason}</small>
            </button>
          </li>)}</ul>
        </nav>
        <div className="algorithm-active">
          <ProblemEditor key={`editor-${problem.id}`} problem={problem} code={code} saveCode={(value) => saveDraft(problem.id, value)}
            onError={actionError} busy={deletion.deleting || !!submitting[problem.id]}
            setBusy={(busy) => setSubmitting((current) => ({ ...current, [problem.id]: busy }))}
            updateProgress={(progress) => setData((current) => {
              if (!current) return current;
              const problems = current.problems.map((item) => item.id === problem.id ? { ...item, ...progress } : item);
              return { ...current, problems, can_reassess: problems.length > 0 && problems.every((item) => item.completed) };
            })} />
          <Tutor key={`tutor-${problem.id}`} problemId={problem.id} language={language} code={code} history={chats[problem.id]?.history ?? []}
            disabled={deletion.deleting} clearChat={() => setChats(({ [problem.id]: _deleted, ...remaining }) => remaining)}
            pending={chats[problem.id]?.pending ?? ""} onError={actionError} updateChat={(pending, turn) => setChats((current) => {
              const history = current[problem.id]?.history ?? [];
              return { ...current, [problem.id]: { pending, history: turn ? [...history, turn] : history } };
            })} />
        </div>
      </div>
    </>}
  </>;
}
