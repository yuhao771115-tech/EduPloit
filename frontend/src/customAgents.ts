import { useEffect, useState } from "react";
import { DemoApiError, demoRequest } from "./demoApi";

export type AgentDraft = { name: string; role_prompt: string; greeting: string };
export type Agent = AgentDraft & { id: string; updated_at: string };

export const customAgentsApi = "/custom-agents";
export const customAgentsPath = "/agents/custom";
export const newAgentPath = `${customAgentsPath}/new`;
export const customAgentLimit = 3;

export function agentPath(id: string) {
  return `${customAgentsPath}/${encodeURIComponent(id)}`;
}

export function useAgentResource<T>(path: string, onSessionExpired: () => void) {
  const [resource, setResource] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [request, setRequest] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void demoRequest<T>(path, "GET", undefined, controller.signal).then((result) => {
      if (!controller.signal.aborted) setResource(result);
    }).catch((reason) => {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError(reason instanceof DemoApiError ? reason.message : "读取失败，请重试。");
    });
    return () => controller.abort();
  }, [path, onSessionExpired, request]);

  return { resource, setResource, error, retry: () => { setError(""); setRequest((value) => value + 1); } };
}
