import { DemoApiError } from "./demoApi";
import { emptyTarget, fillTarget, jobRequest } from "./jobInterview";
import type { ImportedResume, JobTarget, SavedResume } from "./jobInterview";

export function recognizeResume(file: File, signal: AbortSignal) {
  const form = new FormData();
  form.append("file", file);
  return jobRequest<ImportedResume>("/resume", form, signal);
}

// Uploaded files already have a model result. Editor drafts can carry an older
// upload's target, so read the current draft instead of trusting that snapshot.
export function needsRecognition(resume: SavedResume) {
  const uploaded = /\.(pdf|docx|txt)$/i.test(resume.name);
  return !!resume.text?.trim() && (!!resume.document || !uploaded || !resume.target.position?.trim());
}

function explicitFields(text: string) {
  function label(names: string) {
    const pattern = new RegExp("(?:^|[\\s｜|，,；;])(?:" + names + ")[ \\t]*[：:][ \\t]*([^\\n\\r｜|，；;]+)");
    return text.match(pattern)?.[1].trim().slice(0, 100) ?? "";
  }
  return {
    position: label("意向岗位|求职岗位|目标岗位|求职意向"),
    major: label("专业|所学专业"),
    level: label("求职阶段|求职类型"),
    company: label("目标企业|意向公司|意向企业"),
    city: label("目标城市|意向城市|期望工作城市"),
    salary: label("期望薪资|期望薪酬"),
    focus: label("希望重点练习|练习重点|面试重点"),
  };
}

export function resumeTarget(resume: ImportedResume, saved?: SavedResume): JobTarget {
  const draft = saved?.document?.fields;
  const details = draft && [draft.projects, draft.experience, draft.research, draft.skills]
    .map((value) => value?.trim()).filter(Boolean).join("\n").slice(0, 1000);
  const major = draft?.education?.split("\n")[0].split(/[｜|]/)[1]
    ?.replace(/[\s（(·/]*(本科|学士|硕士|博士|专科).*$/, "").trim().slice(0, 100);
  const fallback = draft ? { major, experience: details } : saved?.target ?? {};
  const explicit = explicitFields(resume.text ?? "");
  const local = fillTarget(fillTarget(emptyTarget, fallback), explicit);
  const target = fillTarget(local, resume.target);
  return fillTarget(target, { position: draft?.position, city: explicit.city || target.city || draft?.city });
}

export async function readInterviewResume(saved: SavedResume, signal: AbortSignal) {
  if (!needsRecognition(saved)) return { target: resumeTarget(saved), truncated: saved.truncated, offline: false };
  try {
    const result = await recognizeResume(new File([saved.text], "resume.txt", { type: "text/plain" }), signal);
    return { target: resumeTarget(result, saved), truncated: saved.truncated || result.truncated, offline: false };
  } catch (reason) {
    if (signal.aborted || (reason instanceof DemoApiError && reason.status === 401)) throw reason;
    const target = resumeTarget({ ...saved, target: emptyTarget }, saved);
    if (!Object.values(target).some(Boolean)) throw reason;
    return { target, truncated: saved.truncated, offline: true };
  }
}
