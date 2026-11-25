import type { ReactNode } from "react";

export function WorkspaceHeader({ title, description, context, actions, size = "standard", tone = "spectrum" }: {
  title: string;
  description?: string;
  context?: string;
  actions?: ReactNode;
  size?: "standard" | "compact";
  tone?: "spectrum" | "study" | "create";
}) {
  return (
    <header className={`workspace-hero workspace-hero--${size} workspace-hero--${tone}`}>
      <div className="color-ribbon" aria-hidden="true" />
      <div className="workspace-hero-copy">
        {context && <p className="workspace-hero-context">{context}</p>}
        <h1>{title}</h1>
        {description && <p className="workspace-hero-description">{description}</p>}
      </div>
      {actions && <div className="workspace-hero-actions">{actions}</div>}
    </header>
  );
}
