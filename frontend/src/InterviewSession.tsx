/// <reference types="vite/client" />
import { useEffect, useRef, useState } from "react";
import { DemoApiError } from "./demoApi";
import { makeInterviewerBehavior } from "./interviewerBehavior";
import type { InterviewerBehavior } from "./interviewerBehavior";
import { closedMouth, interviewerPortrait, makeInterviewerEyes, makeInterviewerMouth } from "./interviewerFace";
import type { MouthWeights } from "./interviewerFace";
import { makeInterviewerMotion } from "./interviewerMotion";
import { makeInterviewerWarp } from "./interviewerWarp";
import type { InterviewerWarp } from "./interviewerWarp";
import { jobRequest, maxInterviewRounds, requestInterviewVoice } from "./jobInterview";
import type { InterviewFeeling, InterviewReport, InterviewTurn, JobTarget, VideoObservation } from "./jobInterview";
import { playInterviewVoice, recordInterview } from "./jobInterviewMedia";
import type { ActiveRecording, InterviewRecording, InterviewVoiceClip } from "./jobInterviewMedia";

type Phase = "devices" | "connecting" | "asking" | "speaking"
  | "preparing-voice" | "voice-retrying" | "ready" | "recording" | "transcribing"
  | "transcript-error" | "question-error" | "review" | "reporting" | "complete";

const phaseLabels: Record<Phase, string> = {
  devices: "准备设备", connecting: "正在连接摄像头和麦克风…", asking: "面试官正在准备问题…",
  speaking: "面试官正在提问",
  "preparing-voice": "正在生成本题语音…", "voice-retrying": "正在重试面试官语音…",
  ready: "等待你的回答", recording: "正在听你的回答",
  transcribing: "正在转写回答…", "transcript-error": "本轮转写待重试", "question-error": "本轮提问待重试",
  review: "记录你的面试感受", reporting: "正在整理报告…", complete: "面试已完成",
};

const behaviorByPhase: Record<Phase, InterviewerBehavior | null> = {
  devices: "idle", connecting: "idle", ready: "idle", "transcript-error": "idle", "question-error": "idle",
  asking: "thinking", "preparing-voice": "reacting", "voice-retrying": "reacting", speaking: "speaking",
  recording: "listening", transcribing: "listening", review: null, reporting: null, complete: null,
};

export function InterviewSession({ target, onSessionExpired }: { target: JobTarget; onSessionExpired: () => void }) {
  const [phase, setPhase] = useState<Phase>("devices");
  const [error, setError] = useState("");
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<InterviewTurn[]>([]);
  const [nerves, setNerves] = useState<InterviewFeeling | "">("");
  const [report, setReport] = useState<InterviewReport | null>(null);
  const [cameraFeedback, setCameraFeedback] = useState(true);
  const [cameraActive, setCameraActive] = useState(false);
  const motionLayer = useRef<HTMLDivElement>(null);
  const warpCanvas = useRef<HTMLCanvasElement>(null);
  const warpRenderer = useRef<InterviewerWarp | null>(null);
  const motion = useRef<ReturnType<typeof makeInterviewerMotion> | null>(null);
  const behavior = useRef<ReturnType<typeof makeInterviewerBehavior> | null>(null);
  const speechMouth = useRef<MouthWeights>(closedMouth);
  const mouthCanvas = useRef<HTMLCanvasElement>(null);
  const paintMouth = useRef<Awaited<ReturnType<typeof makeInterviewerMouth>>>(undefined);
  const eyesCanvas = useRef<HTMLCanvasElement>(null);
  const paintEyes = useRef<Awaited<ReturnType<typeof makeInterviewerEyes>>>(undefined);
  const voiceClip = useRef<InterviewVoiceClip | null>(null);
  const playback = useRef<AbortController | null>(null);
  const camera = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const audio = useRef<AudioContext | null>(null);
  const active = useRef<ActiveRecording | null>(null);
  const retainedAnswer = useRef<InterviewRecording | null>(null);
  const lifetime = useRef<AbortController | null>(null);
  const activeTurns = useRef<InterviewTurn[]>([]);
  const videoReviews = useRef<Promise<VideoObservation[]>[]>([]);

  function stopDevices() {
    playback.current?.abort();
    playback.current = null;
    active.current?.discard();
    active.current = null;
    retainedAnswer.current = null;
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = null;
    if (camera.current) camera.current.srcObject = null;
    if (audio.current) void audio.current.close().catch(() => {});
    audio.current = null;
  }

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    const layer = motionLayer.current;
    const director = makeInterviewerBehavior();
    behavior.current = director;
    const driver = layer ? makeInterviewerMotion(layer, undefined, (now, headYaw) => {
      const mouth = director.getState() === "speaking" ? speechMouth.current : closedMouth;
      director.mouthOpening(mouth[1] + .48 * mouth[2] + .41 * mouth[3] + .22 * mouth[4], now);
      const frame = director.sample(now, headYaw);
      paintMouth.current?.(mouth, frame.smile);
      paintEyes.current?.(frame.browLift, frame.blink, frame.eyeX, frame.gazeY, frame.brow);
      return frame;
    }) : null;
    motion.current = driver;
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    function syncMotion() {
      if (preference.matches) {
        driver?.stop();
        paintMouth.current?.(closedMouth);
        paintEyes.current?.(0, 0);
        if (warpCanvas.current) delete warpCanvas.current.dataset.ready;
      } else if (layer?.isConnected) {
        driver?.start();
        if (warpCanvas.current && warpRenderer.current) warpCanvas.current.dataset.ready = "true";
      }
    }
    syncMotion();
    preference.addEventListener("change", syncMotion);
    if (driver) controller.signal.addEventListener("abort", driver.stop, { once: true });
    if (import.meta.env.DEV) {
      const order: InterviewerBehavior[] = ["idle", "listening", "thinking", "speaking", "reacting"];
      window.addEventListener("keydown", (event) => {
        if (!event.altKey || !event.shiftKey || event.code !== "KeyY" || event.repeat || !layer?.isConnected) return;
        event.preventDefault();
        const next = order[(order.indexOf(director.getState()) + 1) % order.length];
        director.setState(next);
        const label = layer.parentElement?.querySelector("[data-interviewer-behavior]");
        if (label) label.textContent = next;
      }, { signal: controller.signal });
    }
    if (mouthCanvas.current) {
      void makeInterviewerMouth(mouthCanvas.current).then((paint) => {
        if (!controller.signal.aborted) paintMouth.current = paint;
      }).catch(() => {});
    }
    if (eyesCanvas.current) {
      void makeInterviewerEyes(eyesCanvas.current).then((paint) => {
        if (!controller.signal.aborted) paintEyes.current = paint;
      }).catch(() => {});
    }
    const stage = warpCanvas.current;
    const mouthSource = mouthCanvas.current;
    const eyeSource = eyesCanvas.current;
    if (stage && mouthSource && eyeSource && driver) {
      void makeInterviewerWarp(stage, mouthSource, eyeSource).then((warp) => {
        if (!warp) return;
        if (controller.signal.aborted) {
          warp.dispose();
          return;
        }
        warpRenderer.current = warp;
        driver.attachWarp(warp);
        if (driver.running()) stage.dataset.ready = "true";
        stage.addEventListener("webglcontextlost", () => {
          delete stage.dataset.ready;
          driver.attachWarp(null);
        }, { once: true, signal: controller.signal });
      }).catch(() => {});
    }
    return () => {
      preference.removeEventListener("change", syncMotion);
      controller.abort();
      driver?.attachWarp(null);
      warpRenderer.current?.dispose();
      warpRenderer.current = null;
      motion.current = null;
      behavior.current = null;
      paintMouth.current = undefined;
      paintEyes.current = undefined;
      stopDevices();
    };
  }, []);

  useEffect(() => {
    const next = behaviorByPhase[phase];
    if (next) behavior.current?.setState(next);
    else motion.current?.stop();
  }, [phase]);

  function failure(reason: unknown, next: Phase) {
    if (lifetime.current?.signal.aborted) return;
    if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
    setError(reason instanceof Error ? reason.message : "请求未完成，请重试。");
    setPhase(next);
  }

  function payload(history: InterviewTurn[]) {
    return { target, replies: history.map(({ question, answer }) => ({ question, answer })) };
  }

  async function start() {
    const signal = lifetime.current?.signal;
    if (!signal || phase !== "devices") return;
    if (!navigator.mediaDevices?.getUserMedia || typeof AudioContext === "undefined") {
      setError("请在 HTTPS 或 localhost 页面用支持摄像头和麦克风的浏览器打开面试。");
      return;
    }
    setPhase("connecting");
    setError("");
    try {
      const context = new AudioContext();
      audio.current = context;
      void context.resume().catch(() => {});
      const devices = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: "user" },
        audio: { echoCancellation: true, noiseSuppression: true },
      });
      if (signal.aborted) {
        devices.getTracks().forEach((track) => track.stop());
        return;
      }
      stream.current = devices;
      if (camera.current) camera.current.srcObject = devices;
      setCameraActive(true);
      await ask([]);
    } catch (reason) {
      stopDevices();
      setCameraActive(false);
      failure(reason instanceof DOMException
        ? new Error("无法开启摄像头或麦克风。请检查浏览器权限和设备连接。")
        : reason, "devices");
    }
  }

  async function ask(history: InterviewTurn[]) {
    const signal = lifetime.current?.signal;
    if (!signal || signal.aborted) return;
    setPhase("asking");
    setError("");
    try {
      const result = await jobRequest<{ question: string }>("/question", payload(history), signal);
      if (signal.aborted) return;
      setQuestion(result.question);
      await speak(result.question);
    } catch (reason) {
      failure(reason, "question-error");
    }
  }

  async function speak(prompt: string) {
    const context = audio.current;
    if (!context || playback.current || lifetime.current?.signal.aborted) return;
    const controller = new AbortController();
    playback.current = controller;
    const { signal } = controller;
    setPhase("preparing-voice");
    setError("");
    try {
      const cached = voiceClip.current;
      const clip = cached?.text === prompt ? cached : {
        text: prompt,
        audio: await requestInterviewVoice(prompt, signal, () => setPhase("voice-retrying")),
      };
      signal.throwIfAborted();
      voiceClip.current = clip;
      setPhase("speaking");
      await playInterviewVoice(clip, context, signal,
        (mouth) => { speechMouth.current = mouth; },
        (strength) => { if (behavior.current?.getState() === "speaking") motion.current?.accent(strength); }, {
          subscribeFrame: (tick) => motion.current?.subscribeFrame(tick) ?? (() => {}),
          sentenceEnd: () => behavior.current?.sentenceEnd(),
        });
      if (!signal.aborted) void record(prompt);
    } catch (reason) {
      if (!signal.aborted) failure(reason, "ready");
    } finally {
      if (playback.current === controller) playback.current = null;
    }
  }

  async function record(prompt: string) {
    const signal = lifetime.current?.signal;
    if (!audio.current || !stream.current || !signal || signal.aborted || active.current) return;
    setError("");
    setPhase("recording");
    let capturing: ActiveRecording | undefined;
    try {
      capturing = recordInterview(stream.current, audio.current, cameraFeedback ? camera.current : null);
      active.current = capturing;
      const recording = await capturing.result;
      if (recording && active.current === capturing && !signal.aborted) await submit(prompt, recording);
    } catch (reason) {
      failure(reason, "ready");
    } finally {
      if (active.current === capturing) active.current = null;
    }
  }

  function replay() {
    active.current?.discard();
    active.current = null;
    void speak(question);
  }

  async function reviewCamera(frames: InterviewRecording["frames"], signal: AbortSignal) {
    if (!frames.length) return [];
    const data = new FormData();
    frames.forEach(({ second, image }, index) => {
      data.append("frames", image, `interview-frame-${index + 1}.jpg`);
      data.append("times", second.toFixed(2));
    });
    try {
      return await jobRequest<VideoObservation[]>("/observations", data, AbortSignal.any([signal, AbortSignal.timeout(25_000)]));
    } catch {
      return [];
    }
  }

  async function submit(prompt: string, recording: InterviewRecording) {
    const signal = lifetime.current?.signal;
    if (!signal || signal.aborted) return;
    active.current = null;
    retainedAnswer.current = recording;
    setPhase("transcribing");
    setError("");
    const data = new FormData();
    data.append("audio", recording.audio);
    try {
      const transcript = await jobRequest<{ answer: string }>("/transcript", data, signal);
      if (signal.aborted) return;
      retainedAnswer.current = null;
      const history = [...activeTurns.current, {
        question: prompt, answer: transcript.answer, measure: recording.measure, video: [],
      }];
      videoReviews.current.push(reviewCamera(recording.frames, signal));
      activeTurns.current = history;
      setTurns(history);
      if (history.length >= maxInterviewRounds) end();
      else void ask(history);
    } catch (reason) {
      failure(reason, "transcript-error");
    }
  }

  function end() {
    motion.current?.stop();
    stopDevices();
    setCameraActive(false);
    setError("");
    setPhase("review");
  }

  async function makeReport() {
    const signal = lifetime.current?.signal;
    if (!signal || signal.aborted || !activeTurns.current.length) return;
    setPhase("reporting");
    setError("");
    try {
      const observations = await Promise.all(videoReviews.current);
      signal.throwIfAborted();
      const reviewed = activeTurns.current.map((turn, index) => ({ ...turn, video: observations[index] ?? [] }));
      const assessment = await jobRequest<InterviewReport>("/report", {
        target,
        feeling: nerves || null,
        replies: reviewed.map((turn) => {
          const { seconds, pauses, speechSeconds, onsetSeconds, pitchVariation, volumeVariation } = turn.measure;
          return {
            question: turn.question, answer: turn.answer, video: turn.video,
            speech: {
              seconds, pauses, speech_seconds: speechSeconds, onset_seconds: onsetSeconds,
              pitch_variation: pitchVariation, volume_variation: volumeVariation, characters_per_minute: speakingRate(turn),
            },
          };
        }),
      }, signal);
      if (signal.aborted) return;
      setTurns(reviewed);
      setReport(assessment);
      setPhase("complete");
    } catch (reason) {
      failure(reason, "review");
    }
  }

  if (report) return <ReportView report={report} turns={turns} nerves={nerves} cameraFeedback={cameraFeedback} />;
  if (phase === "review" || phase === "reporting") return (
    <section className="card interview-panel interview-review">
      <h2>完成面试</h2>
      <p>已回答 {turns.length} 道题。你可以补充自己的感受，帮助下一次练习。</p>
      <label className="input-group">这次作答时有多紧张？
        <select value={nerves} disabled={phase === "reporting"}
          onChange={(event) => setNerves(event.target.value as InterviewFeeling | "")}>
          <option value="">跳过</option>
          <option value="比较放松">比较放松</option>
          <option value="有一点紧张">有一点紧张</option>
          <option value="比较紧张">比较紧张</option>
          <option value="非常紧张">非常紧张</option>
        </select>
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <button type="button" className="primary" disabled={phase === "reporting"} onClick={() => void makeReport()}>
        {phase === "reporting" ? "正在生成报告…" : "生成面试报告"}
      </button>
    </section>
  );

  return (
    <section className="interview-session">
      <div className="interview-stage">
        <div className="interview-feed">
          <div className="interview-host-motion" ref={motionLayer}>
            <img className="interview-host-portrait" src={interviewerPortrait} alt="数字人面试官" />
            <canvas className="interview-host-mouth" ref={mouthCanvas} aria-hidden="true" />
            <canvas className="interview-host-eyes" ref={eyesCanvas} aria-hidden="true" />
            <canvas className="interview-host-stage" ref={warpCanvas} aria-hidden="true" />
          </div>
          <span className="interview-feed-label">数字人面试官</span>
          {import.meta.env.DEV && <span data-interviewer-behavior title="Alt+Shift+Y 切换行为"
            style={{ position: "absolute", top: 10, right: 10, borderRadius: 6, padding: ".25rem .5rem",
              background: "#211d38df", color: "white", fontSize: ".8rem" }}>
            {behaviorByPhase[phase]}
          </span>}
        </div>
        <div className="interview-feed interview-camera">
          <video ref={camera} autoPlay playsInline muted aria-label="你的摄像头预览" />
          {!cameraActive && <span className="interview-camera-status">摄像头尚未开启</span>}
          <span className="interview-feed-label">你的画面</span>
        </div>
      </div>
      <div className="card interview-panel">
        <div className="interview-status-line">
          <h2>{phase === "devices" || phase === "connecting" ? "面试设备" : "视频面试"}</h2>
          <span className="profile-muted" role="status">{phaseLabels[phase]} · 已答 {turns.length}/{maxInterviewRounds} 题</span>
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        {phase === "devices" || phase === "connecting" ? <>
          <p>面试官读完题后会自动开启录音。回答结束后稍作停顿，或点击「结束本轮作答」。录音会发送至转写服务。</p>
          <label className="interview-check">
            <input type="checkbox" checked={cameraFeedback} disabled={phase === "connecting"}
              onChange={(event) => setCameraFeedback(event.target.checked)} />
            允许每题发送最多三张摄像头截图，用于表情和镜头表现分析
          </label>
          <p className="profile-muted">摄像头预览在本机播放。录音和截图用于本场复盘。</p>
          <button type="button" className="primary" disabled={phase === "connecting"} onClick={() => void start()}>
            开启摄像头和麦克风
          </button>
        </> : <>
          <div className="actions">
            {phase === "recording" && <>
              <button type="button" className="primary" onClick={() => active.current?.stop()}>结束本轮作答</button>
              <button type="button" className="secondary" onClick={replay}>重播题目</button>
            </>}
            {(phase === "ready" || phase === "transcript-error") && <>
              <button type="button" className="primary" onClick={() => void speak(question)}>重播题目</button>
              <button type="button" className="secondary" onClick={() => void record(question)}>开始作答</button>
            </>}
            {phase === "transcript-error" && <button type="button" className="secondary" onClick={() => {
              if (retainedAnswer.current) void submit(question, retainedAnswer.current);
            }}>重试转写</button>}
            {phase === "question-error" && <button type="button" className="primary" onClick={() => void ask(activeTurns.current)}>重试提问</button>}
            {turns.length > 0 && ["recording", "ready", "transcript-error", "question-error", "preparing-voice", "voice-retrying", "speaking"].includes(phase)
              && <button type="button" className="secondary" onClick={end}>结束面试</button>}
          </div>
        </>}
      </div>
    </section>
  );
}

function speakingRate(turn: InterviewTurn) {
  const speech = turn.measure.speechSeconds;
  if (speech < .6) return null;
  const characters = Array.from(turn.answer.replace(/[\p{P}\s]/gu, "")).length;
  return Math.min(2000, Math.round(characters * 60 / Math.max(speech, turn.measure.speechSpanSeconds)));
}

function ReportView({ report, turns, nerves, cameraFeedback }: {
  report: InterviewReport;
  turns: InterviewTurn[];
  nerves: string;
  cameraFeedback: boolean;
}) {
  return (
    <div className="interview-report">
      <section className="card interview-panel">
        <h2>面试报告</h2>
        <p className="interview-score"><strong>{report.technical_score}</strong> / 100 · 岗位题练习分</p>
        <h3>岗位技能</h3><p>{report.technical_analysis}</p>
        <h3>回答结构与表达</h3><p>{report.communication_analysis}</p>
        <h3>下次练习</h3><ol>{report.practice.map((item, index) => <li key={index}>{item}</li>)}</ol>
      </section>
      <section className="card interview-panel interview-report-review">
        <div>
          <h2>镜头与语音表现</h2>
          {report.presentation_analysis && <p>{report.presentation_analysis}</p>}
          <h3>临场状态</h3>
          {nerves && <p>你自评本场「{nerves}」。</p>}
          {report.composure_analysis && <p>{report.composure_analysis}</p>}
          <p className="profile-muted">
            语音数据为录音估算。{cameraFeedback && turns.some((turn) => turn.video.length)
              ? "表情与镜头表现基于带时间的截图。"
              : cameraFeedback ? "本场没有取得可用的画面观察。" : "本场未启用画面分析。"}
          </p>
        </div>
        <ol className="interview-list" aria-label="逐题镜头与语音复盘" tabIndex={0}>
          {turns.map((turn, index) => {
            const { seconds, pauses, onsetSeconds, pitchVariation, volumeVariation } = turn.measure;
            const pace = speakingRate(turn);
            return <li key={index}>
              <strong>第 {index + 1} 题</strong>
              <p>作答约 {Math.round(seconds)} 秒 · 可检测停顿 {pauses} 次
                {onsetSeconds !== null && ` · 开口前约 ${onsetSeconds.toFixed(1)} 秒`}
                {pace !== null && ` · 语速约 ${pace} 字符/分钟`}
                {volumeVariation !== null && ` · 音量起伏约 ${volumeVariation} dB`}
                {pitchVariation !== null && ` · 音高起伏约 ${pitchVariation} 半音`}</p>
              {turn.video.map(({ second, description }, imageIndex) => (
                <p key={imageIndex} className="profile-muted">约第 {second.toFixed(1)} 秒 · {description}</p>
              ))}
            </li>;
          })}
        </ol>
      </section>
      <section className="card interview-panel interview-report-rounds">
        <h2>逐题复盘</h2>
        <ol className="interview-list">
          {report.answers.slice().sort((left, right) => left.question_number - right.question_number).map((answer) => (
            <li key={answer.question_number}>
              <h3>第 {answer.question_number} 题</h3>
              <p>{answer.feedback}</p>
              {answer.presentation_feedback && <><h4>表达建议</h4><p>{answer.presentation_feedback}</p></>}
              {answer.improved_answer && <><h4>回答示范</h4><p>{answer.improved_answer}</p></>}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
