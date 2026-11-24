import type { Outline, Section } from "./presentationTypes";

const maxTopics = 18;

export function isComplete(outline: Outline) {
  return !!outline.title.trim() && outline.sections.every((section) => (
    section.title.trim() && section.topics.every((topic) => topic.trim())
  ));
}

export function OutlineEditor({ outline, busy, update }: { outline: Outline; busy: boolean; update: (outline: Outline) => void }) {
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
