import type { TemplateOption } from "./presentationTypes";

export function PresentationTemplatePicker({ templates, selected, recommended, title, disabled, onSelect }: {
  templates: TemplateOption[];
  selected: string;
  recommended?: string;
  title: string;
  disabled: boolean;
  onSelect: (slug: string) => void;
}) {
  return (
    <fieldset className="ppt-template-picker" disabled={disabled}>
      <legend>选择 PPT 风格</legend>
      {templates.length === 0 ? <p className="profile-muted">暂无可用模板。</p> : (
        <div className="ppt-template-grid">
          {templates.map((template) => (
            <label className="ppt-template-option" data-selected={selected === template.slug} key={template.slug}>
              <span className="ppt-template-cover" data-layout={template.cover_layout} aria-hidden="true"
                style={{ backgroundColor: template.cover_background, color: template.cover_foreground }}>
                <img alt="" loading="lazy" decoding="async" width={420} height={236}
                  src={`/api/profile-demo/presentation/templates/covers/${template.cover_asset}?thumbnail=true`} />
                <span className="ppt-template-sample">
                  <span style={{ backgroundColor: template.cover_accent }} />
                  <strong style={{ fontFamily: `"${template.heading_font}", "PingFang SC", sans-serif` }}>{title || "演示文稿"}</strong>
                </span>
              </span>
              <span className="ppt-template-info">
                <span className="ppt-template-name">
                  <input type="radio" name="ppt-template" value={template.slug}
                    checked={selected === template.slug} onChange={() => onSelect(template.slug)} />
                  <strong>{template.name}</strong>
                  {recommended === template.slug && <small>AI 推荐</small>}
                </span>
                <span className="ppt-template-tagline">{template.tagline}</span>
              </span>
            </label>
          ))}
        </div>
      )}
    </fieldset>
  );
}
