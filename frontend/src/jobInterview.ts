import { DemoApiError, demoRequest } from "./demoApi";
import type { SpeechMeasure } from "./jobInterviewMedia";

export const interviewToolsPath = "/interviews";
export const jobInterviewPath = `${interviewToolsPath}/mock`;
export const resumeAgentPath = `${interviewToolsPath}/resume`;
export const interviewPracticePath = `${interviewToolsPath}/practice`;
export const legacyJobInterviewPath = "/interview";
export const jobInterviewApi = "/job-interview";
export const maxInterviewRounds = 5;

export type JobTarget = {
  position: string;
  major: string;
  company: string;
  city: string;
  salary: string;
  level: string;
  focus: string;
  experience: string;
};
export const emptyTarget: JobTarget = {
  position: "", major: "", company: "", city: "", salary: "", level: "", focus: "", experience: "",
};
export type Career = Pick<JobTarget, "position" | "major" | "level" | "focus"> & { reason: string };
export type ImportedResume = { name: string; text: string; target: JobTarget; truncated: boolean };
export type ResumeDraft = Partial<Record<
  "name" | "position" | "phone" | "email" | "city" | "summary" | "education" | "experience" | "projects" | "research" | "skills" | "awards",
  string
>>;
export type SavedResume = ImportedResume & {
  id: string;
  document?: { templateId: string; fields: ResumeDraft; updatedAt: string };
};
export type InterviewFeeling = "比较放松" | "有一点紧张" | "比较紧张" | "非常紧张";
export type VideoObservation = { second: number; description: string };
export type InterviewTurn = { question: string; answer: string; measure: SpeechMeasure; video: VideoObservation[] };
export type InterviewReport = {
  technical_score: number;
  technical_analysis: string;
  communication_analysis: string;
  presentation_analysis?: string | null;
  composure_analysis?: string | null;
  answers: { question_number: number; feedback: string; presentation_feedback?: string | null; improved_answer?: string | null }[];
  practice: string[];
};

export function jobRequest<T>(path: string, body: object, signal?: AbortSignal) {
  return demoRequest<T>(jobInterviewApi + path, "POST", body, signal);
}

const voiceRetryStatuses = new Set([408, 500, 502, 503, 504]);
const voiceError = "面试官语音暂不可用，请重播题目。";
async function fetchInterviewVoice(question: string, signal: AbortSignal): Promise<Blob> {
  const response = await fetch(`/api/profile-demo${jobInterviewApi}/voice`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
    signal,
  });
  if (!response.ok) {
    throw new DemoApiError(response.status, response.status === 401 ? "请登录后继续。" : voiceError);
  }
  const audio = await response.blob();
  if (!audio.size || !audio.type.startsWith("audio/")) throw new Error(voiceError);
  return audio;
}

export async function requestInterviewVoice(question: string, signal: AbortSignal, onRetry: () => void): Promise<Blob> {
  try {
    return await fetchInterviewVoice(question, signal);
  } catch (error) {
    signal.throwIfAborted();
    if (!(error instanceof TypeError || (error instanceof DemoApiError && voiceRetryStatuses.has(error.status)))) throw error;
  }
  onRetry();
  await new Promise<void>((resolve) => window.setTimeout(resolve, 650));
  signal.throwIfAborted();
  try {
    return await fetchInterviewVoice(question, signal);
  } catch (error) {
    signal.throwIfAborted();
    if (error instanceof TypeError) throw new Error(voiceError);
    throw error;
  }
}

export function resumeStorageKey(username: string) {
  return `eduploit.job-interview.resumes.${username.toLowerCase()}`;
}

export function readResumes(key: string): SavedResume[] {
  try {
    const items = JSON.parse(localStorage.getItem(key) ?? "[]") as SavedResume[];
    return Array.isArray(items) ? items.filter((item) => item && typeof item.id === "string" && item.target) : [];
  } catch {
    return [];
  }
}

export function writeResumes(key: string, items: SavedResume[]) {
  try {
    localStorage.setItem(key, JSON.stringify(items));
  } catch {
    throw new Error("当前浏览器无法保存简历，请检查本地存储权限或可用空间。");
  }
}

export function fillTarget(current: JobTarget, values: Partial<JobTarget>): JobTarget {
  const target = { ...current };
  for (const field of Object.keys(emptyTarget) as (keyof JobTarget)[]) {
    const value = values[field]?.trim();
    if (value) target[field] = value;
  }
  return target;
}
