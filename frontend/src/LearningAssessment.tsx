import { useEffect, useRef, useState } from "react";
import { demoRequest } from "./demoApi";
import type { CourseActivity } from "./studyActivity";

const dimensions = [
  ["concept_understanding", "概念理解"],
  ["problem_solving", "解题思路"],
  ["practical_application", "实践应用"],
  ["transfer", "迁移能力"],
  ["retention", "复习保持"],
  ["plan_execution", "计划执行"],
] as const;

type Axis = (typeof dimensions)[number][0];
type Score = { axis: Axis; score: number | null; status: "pending" | "insufficient" | "assessed"; samples: number };
type Assessment = { axes: Score[] };

function Radar({ axes }: { axes: Assessment["axes"] }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const ctx = element.getContext("2d");
    if (!ctx) return;
    const theme = getComputedStyle(element);
    const accent = theme.getPropertyValue("--blue").trim();
    const muted = theme.getPropertyValue("--muted").trim();
    const grid = theme.getPropertyValue("--line").trim();
    ctx.setTransform(2, 0, 0, 2, 0, 0);
    ctx.clearRect(0, 0, 400, 290);

    const x = 200;
    const y = 145;
    const radius = 106;
    const point = (index: number, distance: number) => {
      const angle = index * Math.PI / 3 - Math.PI / 2;
      return [x + Math.cos(angle) * distance, y + Math.sin(angle) * distance] as const;
    };
    for (const ratio of [1, 0.75, 0.5, 0.25]) {
      ctx.beginPath();
      dimensions.forEach((_, index) => ctx.lineTo(...point(index, radius * ratio)));
      ctx.closePath();
      if (ratio === 1) {
        ctx.fillStyle = theme.getPropertyValue("--canvas").trim();
        ctx.fill();
      }
      ctx.strokeStyle = grid;
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    ctx.font = "13px 'Segoe UI', 'Microsoft YaHei', sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const scores = dimensions.map(([key]) => axes.find((axis) => axis.axis === key)?.score ?? null);
    dimensions.forEach(([, label], index) => {
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(...point(index, radius));
      ctx.stroke();
      ctx.fillStyle = muted;
      ctx.fillText(label, ...point(index, radius + 24));
    });

    if (scores.every((score) => score !== null)) {
      ctx.beginPath();
      scores.forEach((score, index) => ctx.lineTo(...point(index, radius * score / 100)));
      ctx.closePath();
      ctx.fillStyle = theme.getPropertyValue("--accent-soft").trim();
      ctx.fill();
    }
    scores.forEach((score, index) => {
      if (score === null) return;
      const next = (index + 1) % scores.length;
      const nextScore = scores[next];
      const location = point(index, radius * score / 100);
      if (nextScore !== null) {
        ctx.beginPath();
        ctx.moveTo(...location);
        ctx.lineTo(...point(next, radius * nextScore / 100));
        ctx.strokeStyle = accent;
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.arc(...location, 3.5, 0, Math.PI * 2);
      ctx.fillStyle = accent;
      ctx.fill();
    });
  }, [axes]);
  return <canvas width={800} height={580} ref={canvas} aria-hidden="true" />;
}

const blankAxes: Score[] = [];

export function LearningAssessment({ courses }: { courses: CourseActivity[] }) {
  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [error, setError] = useState(false);
  const [course, setCourse] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const path = course ? `/assessment?course=${encodeURIComponent(course)}` : "/assessment";
    void demoRequest<Assessment>(path, "GET", undefined, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setAssessment(result); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [course]);

  return (
    <article className="card assessment-card" aria-labelledby="assessment-title">
      <h3 id="assessment-title">六维学习状态</h3>
      {courses.length > 0 && <label className="assessment-scope">
        评估范围
        <select value={course} onChange={(event) => { setAssessment(null); setError(false); setCourse(event.target.value); }}>
          <option value="">全部课程</option>
          {courses.map((item) => <option value={item.key} key={item.key}>{item.subject}</option>)}
        </select>
      </label>}
      <div className="assessment-layout">
        <Radar axes={assessment?.axes ?? blankAxes} />
        <dl className="assessment-scores">
          {dimensions.map(([axis, name]) => {
            const value = assessment?.axes.find((item) => item.axis === axis);
            const label = error ? "暂不可用" : !value ? "读取中" : value.score !== null
              ? `${value.score} 分` : value.status === "insufficient" ? "样本不足" : "待评估";
            return <div key={axis}><dt>{name}</dt><dd>{label}{!!value?.samples && ` · ${value.samples} 项`}</dd></div>;
          })}
        </dl>
      </div>
      {error && <p className="profile-muted" role="status">学习状态读取失败，刷新页面可重试。</p>}
    </article>
  );
}
