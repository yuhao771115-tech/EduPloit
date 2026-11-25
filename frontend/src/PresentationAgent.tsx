import { useLocation } from "react-router";
import { PresentationWorkspace } from "./PresentationWorkspace";
import { presentationPath } from "./WorkspacePages";

export function PresentationAgent({ onSessionExpired }: { onSessionExpired: () => void }) {
  const { pathname } = useLocation();
  return <PresentationWorkspace active={pathname === presentationPath} onSessionExpired={onSessionExpired} />;
}
