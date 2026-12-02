import { useEffect } from "react";
import { demoRequest } from "./demoApi";

export type CourseActivity = {
  key: string;
  subject: string;
  last_active: string;
  latest_bundle_id: string | null;
  repeated_errors: string[];
  seconds: number;
  topics: { topic: string; studied: boolean }[];
  skills: { skill: string; attempts: number; latest_passed: boolean }[];
};

export type StudyActivity = {
  courses: CourseActivity[];
  seconds_7d: number;
  seconds_28d: number;
  days_28d: number;
  usual_minutes: number | null;
  choices: Partial<Record<ResourceKind, number>>;
  suggested_resource: ResourceKind | null;
};

export const resourceNames = { handout: "图文讲义", graph: "知识图谱", video: "讲解视频", reading: "拓展阅读" } as const;
export type ResourceKind = keyof typeof resourceNames;

export function useStudyActivity(bundleId: string | null, sending: boolean, resourceKind?: ResourceKind) {
  useEffect(() => {
    if (!bundleId) return;
    const controller = new AbortController();
    let lastAction = sending ? -Infinity : performance.now();
    let lastBeat = 0;
    let active: { id: string; sequence: number } | null = null;
    let heartbeatPending = false;
    let starting = false;
    let epoch = 0;
    let video: HTMLVideoElement | null = null;
    let videoPosition = 0;

    function mark(event: Event) {
      if (event.isTrusted && event.target instanceof Element &&
          event.target.closest(".course-conversation .conversation-scroll, .course-conversation dialog[open]")) {
        lastAction = performance.now();
      }
    }

    function reset() {
      active = null;
      lastBeat = 0;
      epoch += 1;
    }

    function stop() {
      reset();
      lastAction = -Infinity;
    }

    async function tick() {
      const now = performance.now();
      const foreground = document.visibilityState === "visible" && document.hasFocus();
      const currentVideo = document.querySelector<HTMLVideoElement>(".course-viewer[open] video");
      const playing = foreground && currentVideo && video === currentVideo && !currentVideo.paused
        && !currentVideo.seeking && currentVideo.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA
        && currentVideo.currentTime > videoPosition;
      video = currentVideo;
      videoPosition = video?.currentTime ?? 0;
      if (!foreground || (currentVideo ? !playing : now - lastAction >= 45_000)) {
        if (active || starting) reset();
        return;
      }
      if (!active && !starting) {
        starting = true;
        const generation = epoch;
        try {
          const session = await demoRequest<{ id: string }>(`/profile-activity/sessions/${bundleId}`, "POST",
            resourceKind ? { kind: resourceKind } : undefined, controller.signal);
          if (!controller.signal.aborted && generation === epoch) {
            active = { id: session.id, sequence: 0 };
            lastBeat = performance.now();
          }
        } catch {
          // Timing can restart after a transient error.
        } finally {
          starting = false;
        }
      } else if (active && !heartbeatPending && now - lastBeat >= 14_000) {
        const session = active;
        heartbeatPending = true;
        lastBeat = now;
        session.sequence += 1;
        try {
          await demoRequest(`/profile-activity/sessions/${session.id}/heartbeat`, "POST",
            { sequence: session.sequence }, controller.signal);
        } catch {
          if (active === session) reset();
        } finally {
          heartbeatPending = false;
        }
      }
    }

    const events = ["pointerdown", "keydown", "scroll", "play"] as const;
    events.forEach((event) => document.addEventListener(event, mark, true));
    window.addEventListener("blur", stop);
    document.addEventListener("visibilitychange", stop);
    void tick();
    const timer = window.setInterval(() => void tick(), 1000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      events.forEach((event) => document.removeEventListener(event, mark, true));
      window.removeEventListener("blur", stop);
      document.removeEventListener("visibilitychange", stop);
    };
  }, [bundleId, sending, resourceKind]);
}
