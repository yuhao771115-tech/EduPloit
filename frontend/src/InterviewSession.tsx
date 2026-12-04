import { useEffect, useRef, useState } from "react";
import { DemoApiError } from "./demoApi";
import { interviewerPortrait, makeInterviewerMouth } from "./interviewerFace";
import { jobRequest, maxInterviewRounds, requestInterviewVoice } from "./jobInterview";
import type { InterviewReport, InterviewTurn, JobTarget } from "./jobInterview";
import { playInterviewer, recordInterview } from "./jobInterviewMedia";
import type { ActiveRecording, InterviewRecording } from "./jobInterviewMedia";

const interviewerBlink = new URL("./assets/job-interview/interviewer-blink.webp", import.meta.url).href;
const interviewerHalfBlink = new URL("./assets/job-interview/interviewer-half-blink.webp", import.meta.url).href;
const interviewerExpressions = new URL("./assets/job-interview/interviewer-expressions.mp4", import.meta.url).href;
const interviewerPostures = {
  inhale: new URL("./assets/job-interview/interviewer-inhale.webp", import.meta.url).href,
  emphasis: new URL("./assets/job-interview/interviewer-emphasis.webp", import.meta.url).href,
  release: new URL("./assets/job-interview/interviewer-release.webp", import.meta.url).href,
};

type Phase = "devices" | "connecting" | "asking" | "speaking" | "voice-retrying" | "ready" | "recording" | "transcribing"
  | "transcript-error" | "question-error" | "review" | "reporting" | "complete";

const phaseLabels: Record<Phase, string> = {
  devices: "准备设备", connecting: "正在连接摄像头和麦克风…", asking: "面试官正在准备问题…",
  speaking: "面试官正在提问", "voice-retrying": "正在重试面试官语音…",
  ready: "等待你的回答", recording: "正在听你的回答",
  transcribing: "正在转写回答…", "transcript-error": "本轮转写待重试", "question-error": "本轮提问待重试",
  review: "记录你的面试感受", reporting: "正在整理报告…", complete: "面试已完成",
};

export function InterviewSession({ target, onSessionExpired }: { target: JobTarget; onSessionExpired: () => void }) {
  const [phase, setPhase] = useState<Phase>("devices");
  const [error, setError] = useState("");
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<InterviewTurn[]>([]);
  const [cameraFeedback, setCameraFeedback] = useState(false);
  const [nerves, setNerves] = useState("");
  const [report, setReport] = useState<InterviewReport | null>(null);
  const [cameraActive, setCameraActive] = useState(false);
  const avatar = useRef<HTMLDivElement>(null);
  const expressionVideo = useRef<HTMLVideoElement>(null);
  const mouthCanvas = useRef<HTMLCanvasElement>(null);
  const paintMouth = useRef<Awaited<ReturnType<typeof makeInterviewerMouth>>>(undefined);
  const camera = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const audio = useRef<AudioContext | null>(null);
  const active = useRef<ActiveRecording | null>(null);
  const retainedAnswer = useRef<InterviewRecording | null>(null);
  const observers = useRef<Promise<string>[]>([]);
  const lifetime = useRef<AbortController | null>(null);
  const activeTurns = useRef<InterviewTurn[]>([]);

  function stopDevices() {
    active.current?.discard();
    active.current = null;
    retainedAnswer.current = null;
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = null;
    if (audio.current) void audio.current.close().catch(() => {});
    audio.current = null;
  }

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    if (mouthCanvas.current) {
      void makeInterviewerMouth(mouthCanvas.current).then((paint) => {
        if (!controller.signal.aborted) paintMouth.current = paint;
      }).catch(() => {});
    }
    return () => {
      controller.abort();
      paintMouth.current = undefined;
      stopDevices();
    };
  }, []);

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
      setError("请在 HTTPS 或 localhost 页面用支持音视频的浏览器打开面试。");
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
        ? new Error("无法开启摄像头和麦克风。请检查浏览器权限和设备连接。")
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
    const signal = lifetime.current?.signal;
    const context = audio.current;
    if (!signal || signal.aborted || !context) return;
    setPhase("speaking");
    setError("");
    try {
      void context.resume().catch(() => {});
      const clip = await requestInterviewVoice(prompt, signal, () => setPhase("voice-retrying"));
      if (signal.aborted) return;
      setPhase("speaking");
      const expressions = expressionVideo.current;
      if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        void expressions?.play().catch(() => {});
      }
      try {
        await playInterviewer(clip, context, signal, (mouth, motion) => {
          paintMouth.current?.(mouth);
          const style = avatar.current?.style;
          style?.setProperty("--interview-inhale", motion.inhale.toFixed(3));
          style?.setProperty("--interview-emphasis", motion.emphasis.toFixed(3));
          style?.setProperty("--interview-release", motion.release.toFixed(3));
        });
      } finally {
        expressions?.pause();
      }
      if (!signal.aborted) void record(prompt);
    } catch (reason) {
      failure(reason, "ready");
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
      if (recording && !signal.aborted) await submit(prompt, recording);
    } catch (reason) {
      failure(reason, "ready");
    } finally {
      if (active.current === capturing) active.current = null;
    }
  }

  async function observe(frame: Blob, signal: AbortSignal) {
    const data = new FormData();
    data.append("frame", frame, "frame.jpg");
    try {
      return (await jobRequest<{ description: string }>("/observation", data, signal)).description;
    } catch {
      return "";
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
        question: prompt, answer: transcript.answer, measure: recording.measure, observation: "",
      }];
      observers.current.push(recording.snapshot ? observe(recording.snapshot, signal) : Promise.resolve(""));
      activeTurns.current = history;
      setTurns(history);
      if (history.length >= maxInterviewRounds) end();
      else void ask(history);
    } catch (reason) {
      failure(reason, "transcript-error");
    }
  }

  function end() {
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
      const [assessment, observations] = await Promise.all([
        jobRequest<InterviewReport>("/report", payload(activeTurns.current), signal),
        Promise.all(observers.current),
      ]);
      if (signal.aborted) return;
      setTurns(activeTurns.current.map((turn, index) => ({ ...turn, observation: observations[index] ?? "" })));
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
        <select value={nerves} disabled={phase === "reporting"} onChange={(event) => setNerves(event.target.value)}>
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
        <div className="interview-feed interview-host" data-listening={phase === "recording" ? "true" : undefined}
          data-speaking={phase === "speaking" ? "true" : undefined}>
          <div className="interview-digital-avatar" ref={avatar}>
            <img src={interviewerPortrait} alt="" />
            <div className="interview-avatar-matte">
              <div className="interview-avatar-performance">
                <img src={interviewerPortrait} alt="" />
                {Object.entries(interviewerPostures).map(([gesture, source]) => (
                  <img key={gesture} src={source} alt="" className={`interview-avatar-posture interview-avatar-${gesture}`} />
                ))}
                <video
                  ref={expressionVideo}
                  className="interview-avatar-expressions"
                  src={interviewerExpressions}
                  muted loop playsInline preload="auto" aria-hidden="true"
                  onPlaying={({ currentTarget }) => { currentTarget.dataset.playing = "true"; }}
                  onPause={({ currentTarget }) => { delete currentTarget.dataset.playing; }}
                  onError={({ currentTarget }) => { delete currentTarget.dataset.playing; }}
                />
                <canvas ref={mouthCanvas} className="interview-avatar-mouth" aria-hidden="true" />
                <img src={interviewerHalfBlink} alt="" className="interview-avatar-half-blink" />
                <img src={interviewerBlink} alt="" className="interview-avatar-blink" />
              </div>
            </div>
          </div>
          <span className="interview-feed-label">
            数字人面试官{phase === "speaking" ? " · 提问中" : phase === "recording" ? " · 聆听中" : ""}
          </span>
        </div>
        <div className="interview-feed interview-camera">
          <video ref={camera} autoPlay playsInline muted aria-label="本地摄像头预览" />
          {!cameraActive && <p>摄像头尚未开启</p>}
          <span className="interview-feed-label">你的画面</span>
        </div>
      </div>
      <div className="card interview-panel">
        <div className="interview-status-line">
          <h2>{phase === "devices" || phase === "connecting" ? "设备准备" : "面试问答"}</h2>
          <span className="profile-muted" role="status">{phaseLabels[phase]} · 已答 {turns.length}/{maxInterviewRounds} 题</span>
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        {phase === "devices" || phase === "connecting" ? <>
          <p>面试官读完题后会自动录音。回答结束后稍作停顿，也可以点「结束本轮作答」。语音会发送至转写服务。</p>
          <label className="interview-check">
            <input type="checkbox" checked={cameraFeedback} disabled={phase === "connecting"}
              onChange={(event) => setCameraFeedback(event.target.checked)} />
            允许每轮发送一张摄像头截图，用于画面与可见表情反馈
          </label>
          <p className="profile-muted">摄像头画面在本机预览。开启反馈后才会上传静态截图，EduPloit 不保存录音和截图。</p>
          <button type="button" className="primary" disabled={phase === "connecting"} onClick={() => void start()}>
            开启摄像头和麦克风
          </button>
        </> : <>
          {question && <p className="interview-question">{question}</p>}
          {turns.length > 0 && <details>
            <summary>查看已识别的回答</summary>
            <ol className="interview-list">{turns.map((turn, index) => <li key={index}>
              <strong>{turn.question}</strong><p>{turn.answer}</p>
            </li>)}</ol>
          </details>}
          <div className="actions">
            {phase === "recording" && <button type="button" className="primary" onClick={() => active.current?.stop()}>结束本轮作答</button>}
            {(phase === "ready" || phase === "transcript-error") && <>
              <button type="button" className="primary" onClick={() => void record(question)}>开始作答</button>
              <button type="button" className="secondary" onClick={() => void speak(question)}>重播题目</button>
            </>}
            {phase === "transcript-error" && <button type="button" className="secondary" onClick={() => {
              if (retainedAnswer.current) void submit(question, retainedAnswer.current);
            }}>重试转写</button>}
            {phase === "question-error" && <button type="button" className="primary" onClick={() => void ask(activeTurns.current)}>重试提问</button>}
            {turns.length > 0 && ["recording", "ready", "transcript-error", "question-error"].includes(phase)
              && <button type="button" className="secondary" onClick={end}>结束面试</button>}
          </div>
        </>}
      </div>
    </section>
  );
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
          <h2>镜头与语音复盘</h2>
          {nerves && <p>你的当轮感受：{nerves}。</p>}
          {(nerves === "比较紧张" || nerves === "非常紧张") && <p>下次可先用十秒整理要点，再用「情境、行动、结果」回答一道熟悉的题。</p>}
          <p className="profile-muted">语音数据为本机录音估算，画面观察仅基于单帧。紧张感以你的自述为依据。</p>
          {!cameraFeedback && <p className="profile-muted">本场未开启画面反馈。</p>}
          {cameraFeedback && !turns.some((turn) => turn.observation) && <p className="profile-muted">本场没有生成可用的画面观察。</p>}
        </div>
        <ol className="interview-list" aria-label="逐题镜头与语音观察" tabIndex={0}>
          {turns.map((turn, index) => {
            const { seconds, speechSeconds, pauses, volumeVariation } = turn.measure;
            const pace = Math.round(Array.from(turn.answer.replace(/[\p{P}\s]/gu, "")).length * 60 / seconds);
            return <li key={index}>
              <strong>第 {index + 1} 题</strong>
              <p>作答约 {Math.round(seconds)} 秒 · 可检测停顿 {pauses} 次
                {speechSeconds > 0 && ` · 语速约 ${pace} 字符/分钟`}
                {volumeVariation !== null && ` · 音量起伏约 ${volumeVariation} dB`}</p>
              {turn.observation && <p>{turn.observation}</p>}
            </li>;
          })}
        </ol>
      </section>
      <section className="card interview-panel interview-report-rounds">
        <h2>逐题复盘</h2>
        <ol className="interview-list">
          {turns.map((turn, index) => <li key={index}>
            <h3>{turn.question}</h3>
            <p className="profile-muted">{turn.answer}</p>
            <p>{report.answers.find(({ question_number }) => question_number === index + 1)?.feedback}</p>
          </li>)}
        </ol>
      </section>
    </div>
  );
}
