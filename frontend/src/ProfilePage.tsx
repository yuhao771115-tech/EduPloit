import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Link } from "react-router";
import { LearningAssessment } from "./LearningAssessment";

type NullableText = string | null;
type SelfReportedLevel = "entry" | "basic" | "proficient" | "advanced";
export type AcademicBackground = { major: NullableText; year: NullableText; tools: NullableText };
type Course = {
  subject: string;
  stage: NullableText;
  self_reported_level?: SelfReportedLevel | null;
  studied_topics: string[];
  next_topic: NullableText;
};
type Quote = { turn: number; quote: string };

export type InterviewProfile = {
  schema_version: number;
  academic_background: AcademicBackground;
  knowledge_base: Course[];
  learning_goals: { selected: string[]; current_courses: string[]; priority: NullableText; other: NullableText };
  learning_difficulties: {
    selected: string[];
    example: NullableText;
    course_gaps: { subject: string; topic: NullableText; blocker: NullableText; evidence: Quote }[];
  };
  learning_time: { minutes: number | null; period: NullableText; uncertain: boolean };
  resource_preferences: { formats: string[]; first_choice: NullableText; other: NullableText };
  application_interests: { themes: string[]; other: NullableText };
  evidence: (Quote & { dimension: string })[];
};

export type ProfileDimension = keyof Omit<InterviewProfile, "schema_version" | "evidence">;
export type InterviewAnswers = Partial<Record<ProfileDimension, "answered" | "skipped">>;

function missingHint(answer?: InterviewAnswers[ProfileDimension]) {
  if (answer === "skipped") return "已跳过，可稍后补充。";
  if (answer === "answered") return "已回答，尚无可确认的记录。可回看建档对话核对。";
  return "建档时未问到，可在后续学习中补充。";
}

function Tags({ items, priority }: { items: string[]; priority?: NullableText }) {
  return (
    <ul className="profile-tags">
      {[...new Set(items)].map((item) => (
        <li className="profile-tag" key={item}>{item}{item === priority && <span className="priority-label">优先</span>}</li>
      ))}
    </ul>
  );
}

function shortLabels(items: NullableText[]) {
  return items.flatMap((item) => {
    const label = item?.replace(/(?:\s*[，,：:。；;]\s*|\s+)(?:例如|比如|举例)[\s\S]*$/u, "")
      .replace(/(?:\s*[（(](?:[^（）()]|[（(][^（）()]*[）)])*[）)])+\s*$/u, "").trim();
    return label ? [label] : [];
  });
}

const masteryLabels = {
  entry: "入门",
  basic: "基础",
  proficient: "熟练",
  advanced: "进阶",
  unassessed: "待评估",
} as const;

const legacyStageLevels = new Map<string | null, SelfReportedLevel>([
  ["刚开始接触", "entry"],
  ["入门", "entry"],
  ["学过基础", "basic"],
  ["基础", "basic"],
  ["基本掌握", "basic"],
  ["算是掌握", "proficient"],
  ["已掌握", "proficient"],
  ["熟练", "proficient"],
  ["进阶", "advanced"],
]);
const visibleCourses = 8;

function CourseTags({ courses }: { courses: Course[] }) {
  return (
    <ul className="profile-tags" aria-label="课程">
      {courses.map(({ subject, stage, self_reported_level }, index) => {
        const reportedLevel = self_reported_level === undefined ? legacyStageLevels.get(stage) : self_reported_level;
        const level = reportedLevel ?? "unassessed";
        const status = level === "unassessed" ? masteryLabels[level] : `${masteryLabels[level]}（自述）`;
        return (
          <li className={`profile-tag mastery-${level}`} key={`${subject}-${index}`} title={stage ?? undefined}>
            {subject}<span className="course-level">{status}</span>
          </li>
        );
      })}
    </ul>
  );
}

function KnowledgeTags({ courses }: { courses: Course[] }) {
  return (
    <>
      <ul className="mastery-legend" aria-label="掌握程度图例">
        {Object.entries(masteryLabels).map(([level, label]) => (
          <li key={level}><span className={`mastery-dot mastery-${level}`} aria-hidden="true" />{label}</li>
        ))}
      </ul>
      <CourseTags courses={courses.slice(0, visibleCourses)} />
      {courses.length > visibleCourses && (
        <details className="course-dropdown">
          <summary>其余 {courses.length - visibleCourses} 门课程</summary>
          <CourseTags courses={courses.slice(visibleCourses)} />
        </details>
      )}
      <p className="profile-muted mastery-note">建档等级来自自述。待评估表示目前还没有足够信息定级。</p>
    </>
  );
}

const backgroundFields = [
  { key: "major", label: "专业", placeholder: "如：软件工程" },
  { key: "year", label: "年级", placeholder: "如：大三" },
  { key: "tools", label: "常用工具", placeholder: "如：Python、VS Code" },
] as const;

type SaveBackground = (background: AcademicBackground) => Promise<boolean>;

function BackgroundForm({ background, busy, onSave }: {
  background: AcademicBackground;
  busy: boolean;
  onSave: SaveBackground;
}) {
  const [draft, setDraft] = useState(background);
  const [status, setStatus] = useState("");
  const trimmed = {
    major: draft.major?.trim() || null,
    year: draft.year?.trim() || null,
    tools: draft.tools?.trim() || null,
  };
  const changed = backgroundFields.some(({ key }) => trimmed[key] !== background[key]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!changed || busy) return;
    setStatus("正在保存…");
    if (await onSave(trimmed)) {
      setDraft(trimmed);
      setStatus("已保存到本次画像");
    } else {
      setStatus("保存失败，请重试。");
    }
  }

  return (
    <form className="background-form" onSubmit={submit}>
      <div className="background-fields">
        {backgroundFields.map(({ key, label, placeholder }) => (
          <label className="input-group" key={key}>
            {label}
            <input
              type="text"
              value={draft[key] ?? ""}
              placeholder={placeholder}
              maxLength={180}
              disabled={busy}
              onChange={(event) => {
                setDraft({ ...draft, [key]: event.target.value });
                setStatus("");
              }}
            />
          </label>
        ))}
      </div>
      <div className="background-actions">
        <button className="primary" type="submit" disabled={busy || !changed}>保存学业背景</button>
        <span role="status" className="profile-muted">{status}</span>
      </div>
    </form>
  );
}

function DimensionCard({
  id, title, evolving = false, children,
}: {
  id: string;
  title: string;
  evolving?: boolean;
  children: ReactNode;
}) {
  return (
    <article className="card dimension" id={id} aria-labelledby={id + "-title"}>
      <div className="dimension-heading">
        <h3 id={id + "-title"}>{title}</h3>
        {evolving && <span className="evolving">随学习更新</span>}
      </div>
      <div className="dimension-content">{children}</div>
    </article>
  );
}

export function ProfilePage({ profile, answers, answeredTurns, error, busy, onSaveBackground }: {
  profile: InterviewProfile;
  answers: InterviewAnswers;
  answeredTurns: number;
  error: string;
  busy: boolean;
  onSaveBackground: SaveBackground;
}) {
  const [copyStatus, setCopyStatus] = useState("");
  const { academic_background: background, learning_goals: goals, learning_difficulties: difficulties } = profile;
  const { learning_time: time, resource_preferences: preferences, application_interests: interests } = profile;
  const difficultyTags = shortLabels([...difficulties.selected, ...difficulties.course_gaps.map((gap) => gap.blocker)]);
  const preferenceTags = shortLabels([preferences.first_choice, ...preferences.formats]);
  const identity = [background.major, background.year].filter(Boolean).join(" · ");
  const hasDuration = time.minutes !== null && time.period !== null;
  const duration = hasDuration
    ? time.period + " " + time.minutes + " 分钟"
    : "时长不固定";
  const recorded = {
    academic_background: Boolean(background.major || background.year || background.tools),
    knowledge_base: profile.knowledge_base.length > 0,
    learning_goals: Boolean(goals.selected.length || goals.current_courses.length || goals.priority || goals.other),
    learning_difficulties: difficultyTags.length > 0,
    learning_time: hasDuration || time.uncertain,
    resource_preferences: preferenceTags.length > 0,
    application_interests: Boolean(interests.themes.length || interests.other),
  } satisfies Record<ProfileDimension, boolean>;
  const coverage = Object.values(recorded).filter(Boolean).length;
  const json = JSON.stringify(profile, null, 2);
  const missing = (dimension: ProfileDimension) => <p className="profile-muted">{missingHint(answers[dimension])}</p>;

  async function copyJson() {
    try {
      await navigator.clipboard.writeText(json);
      setCopyStatus("JSON 已复制");
    } catch {
      setCopyStatus("复制失败，可以下载 JSON 文件。");
    }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([json], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "eduploit-profile.json";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <main className="workspace profile-workspace">
      <header className="profile-hero">
        <div>
          {identity && <p className="profile-identity">{identity}</p>}
          <h1>个人信息</h1>
          <p className="profile-description">知识基础、近期目标和学习困难会随你的学习更新。</p>
        </div>
        <nav className="profile-nav" aria-label="画像页面导航">
          <a href="#learning-status">学习状态</a>
          <a href="#profile-dimensions">画像详情</a>
          <a href="#profile-export">导出画像</a>
          <Link to="/onboarding">建档对话</Link>
        </nav>
      </header>
      {error && <p className="error" role="alert">{error}</p>}

      <section id="learning-status" className="profile-section" aria-labelledby="status-title">
        <h2 id="status-title">学习状态</h2>
        <div className="profile-status-grid">
          <article className="card profile-status-item">
            <h3>画像建档</h3>
            <p className="status-value"><span className="status-indicator" aria-hidden="true" />已完成</p>
            <p className="profile-muted">已回答 {answeredTurns} 轮 · 已记录 {coverage} / 7 个维度</p>
          </article>
          <article className="card profile-status-item">
            <h3>当前补强课程</h3>
            <p className="status-value">{goals.current_courses.length ? goals.current_courses.length + " 门" : "尚未选择"}</p>
            {goals.current_courses.length > 0 && <Tags items={goals.current_courses} />}
          </article>
          <article className="card profile-status-item">
            <h3>最近学习活动</h3>
            <p className="status-value">暂无记录</p>
            <p className="profile-muted">学习任务、练习和进度将在这里汇总。</p>
          </article>
        </div>
        <LearningAssessment />
      </section>

      <section id="profile-dimensions" className="profile-section" aria-labelledby="dimensions-title">
        <h2 id="dimensions-title">画像详情</h2>
        <div className="profile-dimension-grid">
          <DimensionCard id="profile-background" title="学业背景">
            <BackgroundForm background={background} busy={busy} onSave={onSaveBackground} />
          </DimensionCard>

          <DimensionCard id="profile-knowledge" title="知识基础" evolving>
            {recorded.knowledge_base ? <KnowledgeTags courses={profile.knowledge_base} /> : missing("knowledge_base")}
          </DimensionCard>

          <DimensionCard id="profile-goals" title="近期学习目标" evolving>
            {goals.selected.length > 0 && <div className="profile-field"><h4>当前目标</h4><Tags items={goals.selected} priority={goals.priority} /></div>}
            {goals.current_courses.length > 0 && <div className="profile-field"><h4>想补的课程</h4><Tags items={goals.current_courses} priority={goals.priority} /></div>}
            {goals.other && <div className="profile-field"><h4>目标补充</h4><Tags items={[goals.other]} /></div>}
            {!recorded.learning_goals && missing("learning_goals")}
          </DimensionCard>

          <DimensionCard id="profile-difficulties" title="学习困难" evolving>
            {recorded.learning_difficulties ? <Tags items={difficultyTags} /> : missing("learning_difficulties")}
          </DimensionCard>

          <DimensionCard id="profile-time" title="学习时间">
            {recorded.learning_time ? (
              <dl className="profile-facts"><div><dt>常规时长</dt><dd>{duration}</dd></div></dl>
            ) : missing("learning_time")}
          </DimensionCard>

          <DimensionCard id="profile-preferences" title="资源偏好">
            {recorded.resource_preferences ? <Tags items={preferenceTags} /> : missing("resource_preferences")}
          </DimensionCard>

          <DimensionCard id="profile-interests" title="应用兴趣">
            {interests.themes.length > 0 && <Tags items={interests.themes} />}
            {interests.other && <p>{interests.other}</p>}
            {!recorded.application_interests && missing("application_interests")}
          </DimensionCard>
        </div>
      </section>

      <section id="profile-export" className="card result profile-section" aria-labelledby="export-title">
        <div className="export-bar">
          <h2 id="export-title">导出画像</h2>
          <div className="export-actions">
            <button className="secondary" type="button" onClick={() => void copyJson()}>复制 JSON</button>
            <button className="primary" type="button" onClick={download}>下载 JSON</button>
          </div>
        </div>
        <p className="copy-status" aria-live="polite">{copyStatus}</p>
        <details className="profile-json">
          <summary>查看原始 JSON</summary>
          <pre tabIndex={0} aria-label="用户画像 JSON">{json}</pre>
        </details>
      </section>
    </main>
  );
}
