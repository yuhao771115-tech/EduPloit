import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";
import { DemoApiError, demoRequest } from "./demoApi";
import { PresentationWorkspace } from "./PresentationWorkspace";
import { presentationPath } from "./WorkspacePages";

type Section = { title: string; topics: string[] };
type Outline = { title: string; subtitle: string; sections: Section[] };
type Message = { role: "user" | "assistant"; content: string };
type OutlineReply = { message: string; outline: Outline | null };
type Element = {
  x: number; y: number; width: number; height: number; color: string; lines: string[] | null;
  font_size: number; line_height: number; bold: boolean;
};
type Slide = { title: string; background: string; elements: Element[] };
type Deck = { id: string; title: string; width: number; height: number; slides: Slide[] };

const maxTopics = 18;
const examples = ["做一份面向大一学生的 7 页广度优先搜索课件。", "做一份 8 页的课程项目答辩 PPT。"];

function isComplete(outline: Outline) {
  return !!outline.title.trim() && outline.sections.every((section) => (
    section.title.trim() && section.topics.every((topic) => topic.trim())
  ));
}

function OutlineEditor({ outline, busy, update }: { outline: Outline; busy: boolean; update: (outline: Outline) => void }) {
  const count = outline.sections.reduce((total, section) => total + section.topics.length, 0);
  function updateSection(index: number, section: Section) {
    update({ ...outline, sections: outline.sections.map((item, position) => position === index ? section : item) });
  }

  return (
    <div className="outline-editor">
      <label className="input-group">演示文稿标题
        <input maxLength={60} value={outline.title} disabled={busy} onChange={(event) => update({ ...outline, title: event.target.value })} />
      </label>
      <label className="input-group">封面副标题（可选）
        <input maxLength={90} value={outline.subtitle} disabled={busy} onChange={(event) => update({ ...outline, subtitle: event.target.value })} />
      </label>
      <div className="outline-directory">
        <h3>目录</h3>
        <ol>{outline.sections.map((section, index) => <li key={index}>{section.title.trim() || "待填写"}</li>)}</ol>
      </div>
      <div className="outline-sections">
        {outline.sections.map((section, sectionIndex) => (
          <fieldset className="outline-section" key={sectionIndex} disabled={busy}>
            <legend>第 {sectionIndex + 1} 部分</legend>
            <div className="outline-row">
              <label className="input-group">大标题
                <input maxLength={36} value={section.title}
                  onChange={(event) => updateSection(sectionIndex, { ...section, title: event.target.value })} />
              </label>
              {outline.sections.length > 1 && <button type="button" className="text-button"
                aria-label={`删除第 ${sectionIndex + 1} 部分`}
                onClick={() => update({ ...outline, sections: outline.sections.filter((_, index) => index !== sectionIndex) })}>删除</button>}
            </div>
            {section.topics.map((topic, topicIndex) => (
              <div className="outline-row" key={topicIndex}>
                <label className="input-group">小标题 {topicIndex + 1}
                  <input maxLength={36} value={topic} onChange={(event) => updateSection(sectionIndex, {
                    ...section, topics: section.topics.map((item, index) => index === topicIndex ? event.target.value : item),
                  })} />
                </label>
                {section.topics.length > 1 && <button type="button" className="text-button"
                  aria-label={`删除第 ${sectionIndex + 1} 部分的小标题 ${topicIndex + 1}`}
                  onClick={() => updateSection(sectionIndex, { ...section, topics: section.topics.filter((_, index) => index !== topicIndex) })}>删除</button>}
              </div>
            ))}
            {count < maxTopics && section.topics.length < 6 && <button type="button" className="text-button"
              onClick={() => updateSection(sectionIndex, { ...section, topics: [...section.topics, ""] })}>＋ 添加小标题</button>}
          </fieldset>
        ))}
      </div>
      {outline.sections.length < 6 && count < maxTopics && <button type="button" className="secondary outline-add" disabled={busy}
        onClick={() => update({ ...outline, sections: [...outline.sections, { title: "", topics: [""] }] })}>＋ 添加部分</button>}
    </div>
  );
}

function Preview({ deck }: { deck: Deck }) {
  const [index, setIndex] = useState(0);
  const slide = deck.slides[index];
  return (
    <div className="ppt-preview">
      <div className="ppt-canvas" role="img" aria-label={`第 ${index + 1} 页，${slide.title}`} style={{
        backgroundColor: slide.background, aspectRatio: `${deck.width} / ${deck.height}`,
      }}>
        {slide.elements.map((element, item) => (
          <div key={item} className="ppt-element" style={{
            left: `${element.x / deck.width * 100}%`, top: `${element.y / deck.height * 100}%`,
            width: `${element.width / deck.width * 100}%`, height: `${element.height / deck.height * 100}%`,
            backgroundColor: element.lines === null ? element.color : undefined,
            color: element.lines === null ? undefined : element.color,
            fontSize: `${element.font_size / deck.width * 100}cqw`,
            lineHeight: `${element.line_height / deck.width * 100}cqw`, fontWeight: element.bold ? 700 : 400,
          }}>{element.lines?.map((line, lineIndex) => <span key={lineIndex}>{line}</span>)}</div>
        ))}
      </div>
      <div className="ppt-controls">
        <button type="button" className="secondary" disabled={index === 0} onClick={() => setIndex(index - 1)}>上一页</button>
        <label className="profile-muted">幻灯片
          <select value={index} onChange={(event) => setIndex(Number(event.target.value))}>
            {deck.slides.map((page, pageIndex) => <option value={pageIndex} key={pageIndex}>{pageIndex + 1}. {page.title}</option>)}
          </select>
        </label>
        <button type="button" className="secondary" disabled={index + 1 === deck.slides.length} onClick={() => setIndex(index + 1)}>下一页</button>
      </div>
      <a className="primary ppt-download" href={`/api/profile-demo/presentation/decks/${deck.id}/download`}>下载 PPTX</a>
    </div>
  );
}

export function PresentationAgent({ onSessionExpired }: { onSessionExpired: () => void }) {
  const [message, setMessage] = useState("");
  const [history, setHistory] = useState<Message[]>([]);
  const [outline, setOutline] = useState<Outline | null>(null);
  const [deck, setDeck] = useState<Deck | null>(null);
  const [showPreview, setShowPreview] = useState(false);
  const [busy, setBusy] = useState<"planning" | "generating" | "persistent-workspace" | null>(null);
  const [planningError, setPlanningError] = useState("");
  const [generationError, setGenerationError] = useState("");
  const inFlight = useRef(false);
  const transcript = useRef<HTMLDivElement>(null);
  const complete = outline !== null && isComplete(outline);
  const planning = busy === "planning";
  const active = window.location.pathname === presentationPath;

  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight;
    if (!active || busy) return;
    const controller = new AbortController();
    // An already-open draft stays available while the previous API is still serving its download.
    void demoRequest("/presentation/threads", "GET", undefined, controller.signal).then(() => {
      if (!controller.signal.aborted && !inFlight.current) setBusy("persistent-workspace");
    }).catch(() => {});
    return () => controller.abort();
  }, [active, history, busy]);

  function updateOutline(next: Outline) {
    setOutline(next);
    setDeck(null);
    setShowPreview(false);
    setGenerationError("");
  }

  function errorMessage(reason: unknown) {
    if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
    return reason instanceof DemoApiError ? reason.message : "请求失败，请稍后重试。";
  }

  async function plan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = message.trim();
    if (!text || inFlight.current) return;
    inFlight.current = true;
    setBusy("planning");
    setPlanningError("");
    try {
      const result = await demoRequest<OutlineReply>("/presentation/outline", "POST", {
        message: text, history: history.slice(-12), outline: complete ? outline : null,
      });
      setHistory([...history, { role: "user", content: text }, { role: "assistant", content: result.message }]);
      setMessage("");
      if (result.outline) updateOutline(result.outline);
    } catch (reason) {
      setPlanningError(errorMessage(reason));
    } finally {
      inFlight.current = false;
      setBusy(null);
    }
  }

  async function generate() {
    if (!outline || !complete || inFlight.current) return;
    inFlight.current = true;
    setBusy("generating");
    setGenerationError("");
    try {
      setDeck(await demoRequest<Deck>("/presentation/decks", "POST", { confirmed_outline: outline, history: history.slice(-12) }));
      setShowPreview(true);
    } catch (reason) {
      setGenerationError(errorMessage(reason));
    } finally {
      inFlight.current = false;
      setBusy(null);
    }
  }

  if (busy === "persistent-workspace") {
    return <PresentationWorkspace active={active} onSessionExpired={onSessionExpired} />;
  }

  return (
    <main className="workspace presentation-workspace">
      <header className="presentation-header">
        <h1>PPT生成智能体</h1>
        <Link className="inline-link" to="/agents">返回智能体工具</Link>
      </header>
      <div className="presentation-layout">
        <section className="card presentation-chat" aria-labelledby="presentation-chat-title">
          <h2 id="presentation-chat-title">需求对话</h2>
          <div className="presentation-transcript presentation-scroll" ref={transcript}
            role="region" aria-label="对话记录" tabIndex={0}>
            {history.length === 0 && <div className="presentation-empty">
              <p>告诉我主题、听众和预计页数，我会先拟一份大纲。</p>
              {examples.map((example) => <button type="button" className="secondary" key={example} disabled={!!busy}
                onClick={() => setMessage(example)}>{example}</button>)}
            </div>}
            {history.map((item, index) => (
              <article className={`message ${item.role}-message`} key={index}>
                <p className="speaker">{item.role === "user" ? "你" : "PPT生成智能体"}</p>
                <p>{item.content}</p>
              </article>
            ))}
            {planning && <p className="profile-muted" role="status">正在安排大纲…</p>}
          </div>
          <form className="presentation-composer" onSubmit={(event) => void plan(event)}>
            {planningError && <p className="error" role="alert">{planningError}</p>}
            <textarea aria-label="演示文稿需求或修改意见" rows={3} value={message} maxLength={2000} disabled={!!busy}
              placeholder="输入主题或大纲修改意见…" onChange={(event) => setMessage(event.target.value)} />
            <button className="primary" type="submit" disabled={!!busy || !message.trim()}>发送</button>
          </form>
        </section>

        <section className="card presentation-result" aria-labelledby="presentation-result-title">
          <div className="presentation-result-header">
            <h2 id="presentation-result-title">{showPreview ? "演示文稿预览" : "编辑大纲"}</h2>
            {deck && <button className="secondary" type="button" disabled={!!busy}
              onClick={() => setShowPreview(!showPreview)}>{showPreview ? "返回大纲" : "查看预览"}</button>}
          </div>
          <div className="presentation-scroll" key={showPreview ? "preview" : "outline"} role="region"
            aria-label={showPreview ? "演示文稿内容" : "大纲内容"} tabIndex={0}>
            {showPreview && deck ? <Preview deck={deck} /> : outline ? (
              <OutlineEditor outline={outline} busy={!!busy} update={updateOutline} />
            ) : <p className="profile-muted">发送需求后，目录和各部分的大标题、小标题会显示在这里。</p>}
          </div>
          {!showPreview && outline && <div className="presentation-result-footer">
            {generationError && <p className="error" role="alert">{generationError}</p>}
            <div className="outline-confirm">
              <span className="profile-muted">{outline.sections.reduce((count, section) => count + section.topics.length, 2)} 页，含封面和目录</span>
              <button type="button" className="primary" disabled={!!busy || !complete} onClick={() => void generate()}>
                {busy === "generating" ? "正在生成 PPT…" : "确认大纲并生成 PPT"}
              </button>
            </div>
          </div>}
        </section>
      </div>
    </main>
  );
}
