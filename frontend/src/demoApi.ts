import type { InterviewProfile, ProfileDimension } from "./ProfilePage";

export type Question = {
  id: string;
  dimension: ProfileDimension;
  message: string;
  prompt: string;
  options: { id: string; label: string }[];
  multiple: boolean;
};

export type Interview = {
  id: string;
  question: Question | null;
  history: { question: Question; selected: string[]; text: string; skipped: boolean }[];
  max_turns: number;
  profile: InterviewProfile | null;
};

export type DemoAccount = { username: string; interview: Interview | null };
export const assistantName = "AI学业助手";

export class DemoApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export async function demoRequest<T>(path: string, method = "GET", body?: object, signal?: AbortSignal): Promise<T> {
  const multipart = body instanceof FormData;
  const response = await fetch(`/api/profile-demo${path}`, {
    method,
    headers: body && !multipart ? { "Content-Type": "application/json" } : undefined,
    body: multipart ? body : body ? JSON.stringify(body) : undefined,
    signal,
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    const detail = typeof data?.detail === "string"
      ? data.detail.replace(/\bQwen\b\s*/gi, assistantName).replaceAll("百炼", "模型服务")
      : "服务暂不可用或输入格式有误，请检查后重试。";
    throw new DemoApiError(response.status, detail);
  }
  return data;
}
