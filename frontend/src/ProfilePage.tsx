import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Link } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import { LearningAssessment } from "./LearningAssessment";
import { ProfileSuggestion } from "./ProfileSuggestion";
import type { Suggestion } from "./ProfileSuggestion";
import { WorkspaceHeader } from "./WorkspaceHeader";
import type { StudyActivity } from "./studyActivity";
import { resourceNames } from "./studyActivity";

type NullableText = string | null;
type SelfReportedLevel = "entry" | "basic" | "proficient" | "advanced";
export type FeedbackPreference = "hint_first" | "explain_mistake" | "walkthrough";
export type AcademicBackground = { major: NullableText; year: NullableText; tools: NullableText };
type Course = {
  subject: string;
  stage: NullableText;
  self_reported_level?: SelfReportedLevel | null;
  mastery?: {
    level: "entry" | "basic";
    basis: "learning_activity" | "demonstrated";
  } | null;
  topic_assessments?: { topic: string; status: "needs_review" | "basic" | "applied"; reason: string; attempt_id?: string | null }[];
  studied_topics: string[];
  next_topic: NullableText;
};
type Quote = { turn: number; quote: string };

export type InterviewProfile = {
  schema_version: number;
  academic_background: AcademicBackground;
  knowledge_base: Course[];
  learning_goals: {
    selected: string[]; current_courses: string[]; priority: NullableText; other: NullableText;
    recent?: { key: string; label: string; quote: string; updated_at: string }[];
  };
  learning_difficulties: {
    selected: string[];
    example: NullableText;
    course_gaps: { subject: string; topic: NullableText; blocker: NullableText; evidence: Quote }[];
    current?: { key: string; label: string; kind: "difficulty" | "preparation"; quote: string; updated_at: string }[];
  };
  learning_time: { minutes: number | null; period: NullableText; uncertain: boolean };
  resource_preferences: { formats: string[]; first_choice: NullableText; other: NullableText };
  application_interests: { themes: string[]; other: NullableText };
  evidence: (Quote & { dimension: string })[];
  feedback_preference: FeedbackPreference | null;
};

export type ProfileDimension = keyof Omit<InterviewProfile, "schema_version" | "evidence" | "feedback_preference">;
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
const levelOrder = { unassessed: 0, entry: 1, basic: 2, proficient: 3, advanced: 4 } as const;

function CourseTags({ courses }: { courses: Course[] }) {
  return (
    <ul className="profile-tags" aria-label="课程">
      {courses.map(({ subject, stage, self_reported_level, mastery }, index) => {
        const reportedLevel = self_reported_level === undefined ? legacyStageLevels.get(stage) : self_reported_level;
        const useObserved = mastery && levelOrder[mastery.level] >= levelOrder[reportedLevel ?? "unassessed"];
        const level = useObserved ? mastery.level : reportedLevel ?? "unassessed";
        const source = useObserved ? (mastery.basis === "demonstrated" ? "作答评估" : "学习记录") : reportedLevel ? "自述" : null;
        return (
          <li className={`profile-tag mastery-${level}`} key={`${subject}-${index}`} title={stage ?? undefined}>
            {subject}<span className="course-level">{masteryLabels[level]}{source && <small>（{source}）</small>}</span>
          </li>
        );
      })}
    </ul>
  );
}

function KnowledgeTags({ courses }: { courses: Course[] }) {
  const training = courses.flatMap((course) => (course.topic_assessments ?? [])
    .filter((topic) => topic.attempt_id).map((topic) => ({ ...topic, course: course.subject })));
  const topicStatus = { needs_review: "需复习", basic: "基础掌握", applied: "能应用" };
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
      <p className="profile-muted mastery-note">课程标签会随对话、资料学习和独立作答更新。</p>
      {training.length > 0 && <details className="course-dropdown">
        <summary>查看题目训练评估</summary>
        <ul>{training.map((item) => <li key={item.attempt_id}>
          <strong>{item.course} · {item.topic} · {topicStatus[item.status]}</strong>
          <p className="profile-muted">{item.reason}</p>
        </li>)}</ul>
      </details>}
    </>
  );
}

function formatStudyTime(seconds: number) {
  return seconds < 60 ? `${seconds} 秒` : `${Math.floor(seconds / 60)} 分钟`;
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

const feedbackOptions = [
  { id: null, label: "未设置" },
  { id: "hint_first", label: "先给提示" },
  { id: "explain_mistake", label: "指出错因" },
  { id: "walkthrough", label: "分步讲解" },
] as const;

type SaveFeedback = (preference: FeedbackPreference | null) => Promise<boolean>;

function FeedbackPreferenceForm({ preference, busy, onSave }: {
  preference: FeedbackPreference | null;
  busy: boolean;
  onSave: SaveFeedback;
}) {
  const [status, setStatus] = useState("");

  async function save(next: FeedbackPreference | null) {
    setStatus("");
    if (await onSave(next)) setStatus(next ? "偏好已保存" : "偏好已清除");
  }

  return (
    <fieldset className="feedback-options" disabled={busy}>
      <legend className="profile-muted">遇到错误或卡住时，你希望得到哪种反馈？</legend>
      <div className="profile-tags">
        {feedbackOptions.map(({ id, label }) => (
          <label key={id ?? "unset"} className="profile-tag feedback-option">
            <input type="radio" name="learning-feedback" checked={preference === id} onChange={() => void save(id)} />
            {label}
          </label>
        ))}
      </div>
      {status && <p className="profile-muted" role="status">{status}</p>}
    </fieldset>
  );
}

export function ProfilePage({ profile, answers, error, busy, onSaveBackground, onSaveFeedback, onSessionExpired, onProfileUpdated }: {
  profile: InterviewProfile;
  answers: InterviewAnswers;
  error: string;
  busy: boolean;
  onSaveBackground: SaveBackground;
  onSaveFeedback: SaveFeedback;
  onSessionExpired: () => void;
  onProfileUpdated: () => void;
}) {
  const [activity, setActivity] = useState<StudyActivity | null>(null);
  const [activityError, setActivityError] = useState(false);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [prefError, setPrefError] = useState("");
  const [savingPreference, setSavingPreference] = useState(false);
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  useEffect(() => {
    const controller = new AbortController();
    let activityRequest: AbortController | undefined;
    function loadActivity() {
      activityRequest?.abort();
      const request = new AbortController();
      activityRequest = request;
      void demoRequest<StudyActivity>(`/profile-activity?timezone=${encodeURIComponent(timezone)}`, "GET", undefined, request.signal)
        .then((value) => {
          if (request.signal.aborted) return;
          setActivity(value);
          setActivityError(false);
        }).catch((reason) => {
          if (request.signal.aborted) return;
          if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
          else setActivityError(true);
        });
    }
    function refreshVisible() {
      if (document.visibilityState === "visible") loadActivity();
    }
    loadActivity();
    document.addEventListener("visibilitychange", refreshVisible);
    void demoRequest<Suggestion[]>("/profile-suggestions", "GET", undefined, controller.signal)
      .then((value) => { if (!controller.signal.aborted) setSuggestions(value.filter((item) => item.status === "pending")); })
      .catch((reason) => {
        if (!controller.signal.aborted && reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      });
    return () => {
      activityRequest?.abort();
      controller.abort();
      document.removeEventListener("visibilitychange", refreshVisible);
    };
  }, [timezone, onSessionExpired]);

  async function confirmResource() {
    const kind = activity?.suggested_resource;
    if (!kind || savingPreference) return;
    setSavingPreference(true);
    setPrefError("");
    try {
      await demoRequest(`/profile-activity/preferred-resource?timezone=${encodeURIComponent(timezone)}`, "POST", { kind });
      setActivity((data) => data && { ...data, suggested_resource: null });
      onProfileUpdated();
    } catch (reason) {
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setPrefError(reason instanceof Error ? reason.message : "暂时无法保存资源偏好。");
    } finally {
      setSavingPreference(false);
    }
  }
  const { academic_background: background, learning_goals: goals, learning_difficulties: difficulties } = profile;
  const recentGoals = goals.recent ?? [];
  const { learning_time: time, resource_preferences: preferences, application_interests: interests } = profile;
  const currentDifficulties = difficulties.current ?? [];
  const difficultyTags = shortLabels([...difficulties.selected, ...difficulties.course_gaps.map((gap) =>
    gap.blocker ?? gap.topic ?? gap.subject), difficulties.example]);
  const visibleDifficulties = difficultyTags.slice(0, 5 - currentDifficulties.length);
  const preferenceTags = shortLabels([preferences.first_choice, ...preferences.formats]);
  const identity = [background.major, background.year].filter(Boolean).join(" · ");
  const hasDuration = time.minutes !== null && time.period !== null;
  const duration = hasDuration
    ? time.period + " " + time.minutes + " 分钟"
    : "时长不固定";
  const recorded = {
    knowledge_base: profile.knowledge_base.length > 0,
    learning_goals: Boolean(recentGoals.length || goals.selected.length || goals.current_courses.length || goals.priority || goals.other),
    learning_difficulties: currentDifficulties.length > 0 || visibleDifficulties.length > 0,
    learning_time: hasDuration || time.uncertain,
    resource_preferences: preferenceTags.length > 0,
    application_interests: Boolean(interests.themes.length || interests.other),
  };
  const missing = (dimension: ProfileDimension) => <p className="profile-muted">{missingHint(answers[dimension])}</p>;

  return (
    <main className="workspace profile-workspace">
      <WorkspaceHeader title="个人信息" context={identity} tone="study"
        description="查看你的学习状态、知识基础、近期目标与学习偏好。"
        actions={<nav className="profile-nav" aria-label="画像页面导航">
          <a href="#learning-status">学习状态</a>
          <a href="#profile-dimensions">画像详情</a>
          <Link to="/onboarding">建档对话</Link>
        </nav>} />
      {error && <p className="error" role="alert">{error}</p>}

      <section id="learning-status" className="profile-section" aria-labelledby="status-title">
        <h2 id="status-title">学习状态</h2>
        <LearningAssessment courses={activity?.courses ?? []} />
      </section>

      <section id="profile-dimensions" className="profile-section" aria-labelledby="dimensions-title">
        <h2 id="dimensions-title">画像详情</h2>
        {suggestions.length > 0 && <details className="card">
          <summary>待确认的画像建议</summary>
          {suggestions.map((item) => <ProfileSuggestion key={item.id} suggestion={item}
            onSessionExpired={onSessionExpired} onAccepted={onProfileUpdated} />)}
        </details>}
        <div className="profile-dimension-grid">
          <DimensionCard id="profile-background" title="学业背景">
            <BackgroundForm background={background} busy={busy} onSave={onSaveBackground} />
          </DimensionCard>

          <DimensionCard id="profile-knowledge" title="知识基础" evolving>
            {recorded.knowledge_base ? <KnowledgeTags courses={profile.knowledge_base} /> : missing("knowledge_base")}
          </DimensionCard>

          <DimensionCard id="profile-goals" title="近期学习目标" evolving>
            {recentGoals.length > 0 && <ul className="observed-courses">{recentGoals.map((goal) => (
              <li key={goal.key}><details>
                <summary>{goal.label}</summary>
                <p>「{goal.quote}」</p>
                <time className="profile-muted" dateTime={goal.updated_at}>{new Date(goal.updated_at).toLocaleDateString("zh-CN")}</time>
              </details></li>
            ))}</ul>}
            {goals.selected.length > 0 && <div className="profile-field"><h4>当前目标</h4><Tags items={goals.selected} priority={goals.priority} /></div>}
            {goals.current_courses.length > 0 && <div className="profile-field"><h4>想补的课程</h4><Tags items={goals.current_courses} priority={goals.priority} /></div>}
            {goals.other && <div className="profile-field"><h4>目标补充</h4><Tags items={[goals.other]} /></div>}
            {!recorded.learning_goals && missing("learning_goals")}
          </DimensionCard>

          <DimensionCard id="profile-difficulties" title="学习困难" evolving>
            {currentDifficulties.length > 0 && <ul className="observed-courses">{currentDifficulties.map((item) => (
              <li key={item.key}><details>
                <summary>{item.label}</summary>
                <p>「{item.quote}」</p>
                <time className="profile-muted" dateTime={item.updated_at}>{new Date(item.updated_at).toLocaleDateString("zh-CN")}</time>
              </details></li>
            ))}</ul>}
            {visibleDifficulties.length > 0 && <Tags items={visibleDifficulties} />}
            {!recorded.learning_difficulties && missing("learning_difficulties")}
          </DimensionCard>

          <DimensionCard id="profile-time" title="学习时间">
            {activityError && <p className="error" role="status">暂时无法读取学习时长。</p>}
            {recorded.learning_time ? (
              <dl className="profile-facts"><div><dt>本人设定</dt><dd>{duration}</dd></div></dl>
            ) : missing("learning_time")}
            {activity && <dl className="profile-facts">
              <div><dt>近 7 天有效学习</dt><dd>{formatStudyTime(activity.seconds_7d)}</dd></div>
              <div><dt>近 28 天</dt><dd>{formatStudyTime(activity.seconds_28d)} · {activity.days_28d} 天</dd></div>
              {activity.usual_minutes !== null && <div><dt>观察到的单次节奏</dt><dd>约 {activity.usual_minutes} 分钟</dd></div>}
            </dl>}
          </DimensionCard>

          <DimensionCard id="profile-preferences" title="资源偏好">
            {recorded.resource_preferences ? <Tags items={preferenceTags} /> : missing("resource_preferences")}
            {activity && Object.keys(activity.choices).length > 0 && <dl className="profile-facts">
              {Object.entries(resourceNames).map(([kind, label]) => <div key={kind}>
                <dt>{label}</dt><dd>近 28 天主动选择 {activity.choices[kind as keyof typeof resourceNames] ?? 0} 次</dd>
              </div>)}
            </dl>}
            {activity?.suggested_resource && preferences.first_choice !== resourceNames[activity.suggested_resource] &&
              <button className="secondary" type="button" disabled={savingPreference} onClick={() => void confirmResource()}>
                设为首选{resourceNames[activity.suggested_resource]}
              </button>}
            {prefError && <p className="error" role="alert">{prefError}</p>}
          </DimensionCard>

          <DimensionCard id="profile-interests" title="应用兴趣">
            {interests.themes.length > 0 && <Tags items={interests.themes} />}
            {interests.other && <p>{interests.other}</p>}
            {!recorded.application_interests && missing("application_interests")}
          </DimensionCard>

          <DimensionCard id="profile-feedback" title="学习反馈偏好">
            <FeedbackPreferenceForm preference={profile.feedback_preference} busy={busy} onSave={onSaveFeedback} />
          </DimensionCard>
        </div>
      </section>

    </main>
  );
}
