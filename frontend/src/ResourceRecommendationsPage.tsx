import { useEffect, useState } from "react";
import { demoRequest, DemoApiError } from "./demoApi";
import { WorkspaceHeader } from "./WorkspaceHeader";
import "./resourceRecommendations.css";

export const recommendationPath = "/recommendations";

const kinds = {
  video: { label: "视频", action: "观看视频" },
  reading: { label: "阅读", action: "打开资料" },
  interactive: { label: "交互演示", action: "体验演示" },
  exercise: { label: "练习", action: "开始练习" },
} as const;

type Kind = keyof typeof kinds;
type Resource = {
  slug: string;
  title: string;
  description: string;
  course: string;
  provider: string;
  kind: Kind;
  level: "基础" | "应用";
  url: string;
  cover_url: string | null;
  duration_seconds: number;
  topics: string[];
  reason: string | null;
};
type Feed = { personalized: boolean; resources: Resource[] };

function durationLabel(resource: Resource) {
  if (resource.kind !== "video") return `约 ${Math.ceil(resource.duration_seconds / 60)} 分钟`;
  const minutes = Math.floor(resource.duration_seconds / 60);
  const seconds = resource.duration_seconds % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

function ResourceCard({ resource }: { resource: Resource }) {
  const [failedCoverUrl, setFailedCoverUrl] = useState<string | null>(null);
  const kind = kinds[resource.kind];
  const isVideo = resource.kind === "video";
  const coverUrl = resource.cover_url === failedCoverUrl ? null : resource.cover_url;
  return (
    <article className="recommendation-card" data-kind={resource.kind}>
      <a className="recommendation-cover" href={resource.url} target="_blank" rel="noreferrer"
        aria-label={`${kind.action}：${resource.title}`}>
        {isVideo && coverUrl ? (
          <img className="recommendation-video-cover" src={coverUrl} alt="" loading="lazy"
            referrerPolicy="no-referrer" onError={() => setFailedCoverUrl(coverUrl)} />
        ) : (
          <div className="recommendation-preview">
            {coverUrl && (
              <img className="recommendation-book-cover" src={coverUrl} alt="" loading="lazy"
                referrerPolicy="no-referrer" onError={() => setFailedCoverUrl(coverUrl)} />
            )}
            <div className="recommendation-preview-topics">
              <span>{resource.kind === "exercise" ? "练习主题" : "学习要点"}</span>
              <ul>
                {resource.topics.slice(0, coverUrl ? 3 : 5).map((topic) => <li key={topic}>{topic}</li>)}
              </ul>
            </div>
          </div>
        )}
        {isVideo && <span className="recommendation-video-duration">{durationLabel(resource)}</span>}
      </a>
      <div className="recommendation-card-body">
        <p className="recommendation-card-meta"><span>{resource.course}</span><span>{kind.label} · {resource.level}</span></p>
        <h2>{resource.title}</h2>
        <p className="recommendation-card-description">{resource.description}</p>
        {resource.reason && <p className="recommendation-card-reason">{resource.reason}</p>}
        <div className="recommendation-card-footer">
          <small>{resource.provider}{!isVideo && ` · ${durationLabel(resource)}`}</small>
          <a href={resource.url} target="_blank" rel="noreferrer" aria-label={`${kind.action}：${resource.title}`}>
            {kind.action} <span aria-hidden="true">↗</span>
          </a>
        </div>
      </div>
    </article>
  );
}

export function ResourceRecommendationsPage({ onSessionExpired }: { onSessionExpired: () => void }) {
  const [feed, setFeed] = useState<Feed | null>(null);
  const [error, setError] = useState("");
  const [request, setRequest] = useState(0);
  const [course, setCourse] = useState("");
  const [kind, setKind] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    void demoRequest<Feed>("/resource-recommendations", "GET", undefined, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setFeed(result); })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
        else setError("暂时无法获取推荐资源。");
      });
    return () => controller.abort();
  }, [onSessionExpired, request]);

  const courses = [...new Set(feed?.resources.map((resource) => resource.course))];
  const visible = feed?.resources.filter((resource) => (!course || resource.course === course)
    && (!kind || resource.kind === kind)) ?? [];

  return (
    <main className="workspace recommendation-workspace">
      <WorkspaceHeader title="个性化资源推送" tone="study"
        description="根据近期学习、易错知识点和资源偏好，找到适合下一步学习的内容。" />
      {error ? (
        <div className="recommendation-feedback">
          <p role="alert">{error}</p>
          <button type="button" className="secondary" onClick={() => setRequest((value) => value + 1)}>重试</button>
        </div>
      ) : !feed ? (
        <p className="recommendation-feedback" role="status">正在整理推荐资源…</p>
      ) : (
        <>
          <div className="recommendation-toolbar">
            <div>
              <h2>{feed.personalized ? "为你推荐" : "精选学习资源"}</h2>
              {!feed.personalized && <p>积累学习和作答记录后，推荐会随学习进度更新。</p>}
            </div>
            <div className="recommendation-filters">
              <label>课程 <select value={course} onChange={(event) => setCourse(event.target.value)}>
                <option value="">全部课程</option>
                {courses.map((name) => <option key={name}>{name}</option>)}
              </select></label>
              <label>类型 <select value={kind} onChange={(event) => setKind(event.target.value)}>
                <option value="">全部类型</option>
                {Object.entries(kinds).map(([key, item]) => <option key={key} value={key}>{item.label}</option>)}
              </select></label>
            </div>
          </div>
          {visible.length ? (
            <div className="recommendation-grid">
              {visible.map((resource) => <ResourceCard key={resource.slug} resource={resource} />)}
            </div>
          ) : (
            <p className="recommendation-feedback" role="status">
              {feed.resources.length ? "当前筛选没有匹配的资源。" : "资源库暂时没有可推荐的内容。"}
            </p>
          )}
        </>
      )}
    </main>
  );
}
