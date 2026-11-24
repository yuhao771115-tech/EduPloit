import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { demoRequest } from "./demoApi";

const dimensions = [
  ["concept_understanding", "概念理解"],
  ["problem_solving", "解题思路"],
  ["practical_application", "实践应用"],
  ["transfer", "迁移能力"],
  ["retention", "复习保持"],
  ["plan_execution", "计划执行"],
] as const;

type Axis = (typeof dimensions)[number][0];
type Score = {
  axis: Axis; score: number | null; status: "pending" | "insufficient" | "assessed"; samples: number;
  skills: { skill: string; samples: number; average: number; weight: number }[];
  on_time: number | null;
};
type Assessment = { as_of: string; rule_version: number; axes: Score[] };

const evidenceRules: Record<Axis, string> = {
  concept_understanding: "概念题首次作答得分 ÷ 满分。至少 3 题，覆盖 2 个知识点。",
  problem_solving: "识别条件、选择方法、说明步骤各 0–2 分，再除以 6。至少 3 条有效记录，覆盖 2 个知识点。",
  practical_application: "按实际通过的项目验收项计分。至少 2 个独立任务。",
  transfer: "按新情境中的方法选择、调整和验证计分。至少 2 项独立变式。",
  retention: "首次通过 48 小时至 14 天后，用同难度新题复查。至少覆盖 2 个知识点。",
  plan_execution: "按期完成步骤数 ÷ 已到期步骤数。最近 14 天至少有 3 个到期步骤。",
};

const percentage = new Intl.NumberFormat("zh-CN", { style: "percent", maximumFractionDigits: 1 });

function Radar({ axes }: { axes: Assessment["axes"] }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx) return;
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
        ctx.fillStyle = "#f4f7ff";
        ctx.fill();
      }
      ctx.strokeStyle = "#d8e2f6";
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
      ctx.fillStyle = "#465779";
      ctx.fillText(label, ...point(index, radius + 24));
    });

    if (scores.every((score) => score !== null)) {
      ctx.beginPath();
      scores.forEach((score, index) => ctx.lineTo(...point(index, radius * score / 100)));
      ctx.closePath();
      ctx.fillStyle = "#dae6ff";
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
        ctx.strokeStyle = "#315dd6";
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.arc(...location, 3.5, 0, Math.PI * 2);
      ctx.fillStyle = "#315dd6";
      ctx.fill();
    });
  }, [axes]);
  return <canvas width={800} height={580} ref={canvas} aria-hidden="true" />;
}

const blankAxes: Score[] = [];

export function LearningAssessment() {
  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void demoRequest<Assessment>("/assessment", "GET", undefined, controller.signal)
      .then(setAssessment)
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, []);

  return (
    <article className="card assessment-card" aria-labelledby="assessment-title">
      <div className="assessment-header">
        <h3 id="assessment-title">六维学习状态</h3>
        <p className="profile-muted">最近 30 天练习 · 最近 14 天计划</p>
      </div>
      <div className="assessment-layout">
        <Radar axes={assessment?.axes ?? blankAxes} />
        <dl className="assessment-scores">
          {dimensions.map(([axis, name]) => {
            const value = assessment?.axes.find((item) => item.axis === axis);
            const label = error ? "暂不可用" : !value ? "读取中" : value.score !== null
              ? `${value.score} 分 · ${value.samples} 条` : value.status === "insufficient"
                ? `样本不足 · ${value.samples} 条` : "待评估";
            return <div key={axis}><dt>{name}</dt><dd>{label}</dd></div>;
          })}
        </dl>
      </div>
      {error && <p className="profile-muted" role="status">学习状态读取失败，刷新页面可重试。</p>}
      {assessment && (
        <>
          <p className="profile-muted">个人总览 · 统计截至 {new Date(assessment.as_of).toLocaleDateString("zh-CN")} · 规则 v{assessment.rule_version}</p>
          <details className="assessment-basis">
            <summary>查看六维评分依据</summary>
            <p className="profile-muted">前五维先求各知识点的实际平均得分，再按有效样本数的平方根分配权重。聊天次数和浏览时长不计分。</p>
            <dl>
              {dimensions.map(([axis, name]) => {
                const result = assessment.axes.find((item) => item.axis === axis);
                return <div key={axis}>
                  <dt>{name}</dt>
                  <dd>{evidenceRules[axis]}</dd>
                  {result && <dd className="profile-muted">当前 {result.samples} 条有效记录{result.on_time != null && `，其中 ${result.on_time} 条按期完成`}</dd>}
                  {!!result?.skills?.length && <dd><ul>{result.skills.map((item) => (
                    <li key={item.skill}>{item.skill} · {item.samples} 条 · 平均得分 {percentage.format(item.average)} · 权重 {percentage.format(item.weight)}</li>
                  ))}</ul></dd>}
                </div>;
              })}
            </dl>
            <Link className="inline-link" to="/learning?practice=1">进行基础小测</Link>
          </details>
        </>
      )}
    </article>
  );
}
