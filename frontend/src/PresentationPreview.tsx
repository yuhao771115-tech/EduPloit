import type { CSSProperties } from "react";
import { PresentationChart } from "./PresentationChart";
import type { Deck, TextDraft } from "./presentationTypes";

export function PresentationPreview({ deck, index, setIndex, editable, editing, setEditing, busy, onSave }: {
  deck: Deck;
  index: number;
  setIndex: (index: number) => void;
  editable: boolean;
  editing: TextDraft | null;
  setEditing: (draft: TextDraft | null) => void;
  busy: boolean;
  onSave: () => Promise<void>;
}) {
  const slide = deck.slides[index];
  const locked = busy || !!editing;
  const value = editing?.value.trim() ?? "";
  const saveable = editing && (value || editing.field.optional) && value !== editing.field.value;
  return (
    <div className="ppt-preview">
      {editable && <p className="profile-muted">点击幻灯片上的文字即可编辑。</p>}
      <div className="ppt-canvas" role="region" aria-label={`第 ${index + 1} 页，${slide.title}`} style={{
        backgroundColor: slide.background, aspectRatio: `${deck.width} / ${deck.height}`,
      }}>
        {slide.elements.map((element, item) => {
          const field = element.editable;
          const position: CSSProperties = {
            left: `${element.x / deck.width * 100}%`, top: `${element.y / deck.height * 100}%`,
            width: `${element.width / deck.width * 100}%`, height: `${element.height / deck.height * 100}%`,
          };
          if (element.asset) {
            return <img className="ppt-element ppt-art" style={position} key={item} alt=""
              src={`/api/profile-demo/presentation/templates/covers/${element.asset}`} />;
          }
          if (element.chart) {
            return <PresentationChart key={item} chart={element.chart} color={element.color}
              font={element.font} width={element.width} height={element.height} position={position} />;
          }
          const style: CSSProperties = {
            ...position,
            backgroundColor: element.lines === null && element.filled !== false ? element.color : undefined,
            border: element.stroke ? `${(element.stroke_width ?? 0) / deck.width * 100}cqw solid ${element.stroke}` : undefined,
            borderRadius: element.shape === "ellipse" ? "50%" : element.radius ? `${element.radius / deck.width * 100}cqw` : undefined,
            clipPath: element.shape === "arrow" ? "polygon(0 32%, 60% 32%, 60% 0, 100% 50%, 60% 100%, 60% 68%, 0 68%)" : undefined,
            color: element.lines === null ? undefined : element.color,
            fontSize: `${element.font_size / deck.width * 100}cqw`,
            lineHeight: `${element.line_height / deck.width * 100}cqw`, fontWeight: element.bold ? 700 : 400,
            fontFamily: element.font ? `"${element.font}", "PingFang SC", ${element.font === "Microsoft YaHei" ? "sans-serif" : "serif"}` : undefined,
            textAlign: element.align,
          };
          const lines = element.lines?.map((line, lineIndex) => <span key={lineIndex}>{line}</span>);
          if (editing && field?.key === editing.field.key) {
            return <textarea className="ppt-element ppt-inline-input" style={position} key={item}
              autoFocus aria-label={`编辑${field.label}`} maxLength={field.max_length} value={editing.value}
              disabled={busy} onChange={(event) => setEditing({ field, value: event.target.value.replaceAll(/[\r\n]+/g, " ") })}
              onKeyDown={(event) => {
                if (event.nativeEvent.isComposing) return;
                if (event.key === "Escape") setEditing(null);
                if (event.key === "Enter") {
                  event.preventDefault();
                  if (saveable && !busy) void onSave();
                }
              }} />;
          }
          if (editable && field) {
            return <button type="button" className="ppt-element ppt-text-target" style={style} key={item}
              aria-label={`编辑${field.label}`} disabled={locked}
              onClick={() => setEditing({ field, value: field.value })}>{lines}</button>;
          }
          return <div className="ppt-element" style={style} key={item}
            aria-hidden={element.lines === null ? true : undefined}>{lines}</div>;
        })}
      </div>
      {editing && <div className="ppt-edit-toolbar">
        <span className="profile-muted">{editing.field.label} · 最多 {editing.field.max_length} 字</span>
        <button className="secondary" type="button" disabled={busy} onClick={() => setEditing(null)}>取消</button>
        <button className="primary" type="button" disabled={busy || !saveable} onClick={() => void onSave()}>保存文字</button>
      </div>}
      <div className="ppt-controls">
        <button type="button" className="secondary" disabled={locked || index === 0} onClick={() => setIndex(index - 1)}>上一页</button>
        <label className="profile-muted">幻灯片
          <select aria-label="幻灯片" value={index} disabled={locked} onChange={(event) => setIndex(Number(event.target.value))}>
            {deck.slides.map((page, pageIndex) => <option value={pageIndex} key={pageIndex}>{pageIndex + 1}. {page.title}</option>)}
          </select>
        </label>
        <button type="button" className="secondary" disabled={locked || index + 1 === deck.slides.length}
          onClick={() => setIndex(index + 1)}>下一页</button>
      </div>
      {!locked && <a className="primary ppt-download" href={`/api/profile-demo/presentation/decks/${deck.id}/download`}>下载 PPTX</a>}
    </div>
  );
}
