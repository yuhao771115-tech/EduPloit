import { useEffect, useId, useRef } from "react";
import type { CSSProperties } from "react";
import "./tutorHandout.css";

type Point = { title: string; body: string };
type TreeNode = { label: string; left?: string | null; right?: string | null };
type TreeFigure = { kind: "tree"; caption: string; root: string; nodes: TreeNode[] };
type Figure = TreeFigure | { kind: "flow"; caption: string; steps: Point[] };

export type Handout = {
  title: string;
  subject: string;
  audience: string;
  minutes: number;
  summary: string;
  objectives: string[];
  concepts: Point[];
  modules?: Point[];
  example: { title: string; setup: string; figure: Figure; walkthrough: Point[] };
  comparison: { title: string; rows: { name: string; rule: string; example: string }[] };
  pitfalls: Point[];
  self_check: { question: string; answer: string; explanation: string };
  source_files: string[];
};

function BinaryTree({ figure }: { figure: TreeFigure }) {
  const nodes = new Map(figure.nodes.map((node) => [node.label, node]));
  const positions: { label: string; x: number; y: number }[] = [];
  const links: { key: string; style: CSSProperties }[] = [];

  function place(label: string, x: number, y: number, spread: number) {
    const node = nodes.get(label);
    if (!node) return;
    positions.push({ label, x, y });
    for (const [child, offset] of [[node.left, -spread], [node.right, spread]] as const) {
      if (!child) continue;
      const dy = 34;
      const relativeHeight = dy / 1.65;
      const length = Math.hypot(offset, relativeHeight);
      const angle = Math.atan2(relativeHeight, offset);
      links.push({ key: child, style: { left: `${x}%`, top: `${y}%`, width: `${length}cqw`, transform: `rotate(${angle}rad)` } });
      place(child, x + offset, y + dy, spread / 2);
    }
  }

  place(figure.root, 50, 16, 23);
  const description = figure.nodes.flatMap((node) => [
    node.left ? `${node.label} 的左孩子是 ${node.left}` : "",
    node.right ? `${node.label} 的右孩子是 ${node.right}` : "",
  ]).filter(Boolean).join("，");

  return <div className="handout-tree" role="img" aria-label={`根节点 ${figure.root}。${description}。`}>
    {links.map((link) => <span aria-hidden="true" className="handout-tree-link" key={link.key} style={link.style} />)}
    {positions.map((node) => <span aria-hidden="true" className={`handout-tree-node${node.label === figure.root ? " is-root" : ""}`}
      key={node.label} style={{ left: `${node.x}%`, top: `${node.y}%` }}>{node.label}</span>)}
  </div>;
}

function HandoutFigure({ figure }: { figure: Figure }) {
  return <figure className="handout-figure">
    {figure.kind === "tree" ? <BinaryTree figure={figure} /> : (
      <ol className="handout-flow">{figure.steps.map((step, index) => (
        <li key={index}><span className="handout-step-index" aria-hidden="true">{index + 1}</span>
          <div><strong>{step.title}</strong><p>{step.body}</p></div></li>
      ))}</ol>
    )}
    <figcaption>{figure.caption}</figcaption>
  </figure>;
}

export function TutorHandoutDialog({ handout, onClose, actions }: {
  handout: Handout;
  onClose: () => void;
  actions?: React.ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  return <dialog className="handout-dialog" ref={dialog} aria-labelledby={titleId}
    onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <div className="handout-toolbar">
      <span>图文讲义</span>
      <div className="resource-viewer-actions">
        {actions}
        <button className="secondary" type="button" onClick={onClose}>关闭</button>
      </div>
    </div>
    <article className="handout-document">
      <header className="handout-hero">
        <div className="handout-intro">
          <p className="handout-subject">{handout.subject}</p>
          <h2 id={titleId}>{handout.title}</h2>
          <p className="handout-summary">{handout.summary}</p>
          <p className="handout-meta"><span>{handout.audience}</span><span>约 {handout.minutes} 分钟</span></p>
        </div>
        <div className="handout-objectives">
          <h3>学完你能做到</h3>
          <ul>{handout.objectives.map((objective, index) => <li key={index}>{objective}</li>)}</ul>
        </div>
      </header>

      {!!handout.modules?.length && <section className="handout-section">
        <h3>课程知识架构</h3>
        <div className="handout-concepts">{handout.modules.map((module) => (
          <div key={module.title}><h4>{module.title}</h4><p>{module.body}</p></div>
        ))}</div>
      </section>}

      <section className="handout-section">
        <h3>核心概念</h3>
        <div className="handout-concepts">{handout.concepts.map((concept, index) => (
          <div key={index}><h4>{concept.title}</h4><p>{concept.body}</p></div>
        ))}</div>
      </section>

      <section className="handout-section">
        <h3>{handout.example.title}</h3>
        <p className="handout-setup">{handout.example.setup}</p>
        <div className="handout-example">
          <HandoutFigure figure={handout.example.figure} />
          <ol className="handout-walkthrough">{handout.example.walkthrough.map((step, index) => (
            <li key={index}><span className="handout-step-index" aria-hidden="true">{index + 1}</span>
              <div><h4>{step.title}</h4><p>{step.body}</p></div></li>
          ))}</ol>
        </div>
      </section>

      <section className="handout-section">
        <h3>{handout.comparison.title}</h3>
        <div className="handout-comparisons">{handout.comparison.rows.map((row, index) => (
          <div key={index}><h4>{row.name}</h4><p>{row.rule}</p><p className="handout-result">{row.example}</p></div>
        ))}</div>
      </section>

      <div className="handout-closing">
        <section className="handout-section handout-pitfalls">
          <h3>常见误区</h3>
          <ul>{handout.pitfalls.map((item, index) => <li key={index}><h4>{item.title}</h4><p>{item.body}</p></li>)}</ul>
        </section>
        <section className="handout-section handout-check">
          <h3>随堂自测</h3>
          <p>{handout.self_check.question}</p>
          <details>
            <summary>查看答案与解析</summary>
            <p><strong>{handout.self_check.answer}</strong></p>
            <p>{handout.self_check.explanation}</p>
          </details>
        </section>
      </div>
      {handout.source_files.length > 0 && <footer className="handout-sources">
        <h3>参考资料</h3><ul>{handout.source_files.map((file) => <li key={file}>{file}</li>)}</ul>
      </footer>}
    </article>
  </dialog>;
}
