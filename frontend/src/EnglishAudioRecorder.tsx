import { useEffect, useRef, useState } from "react";

export const recordingFormats = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];
const recordingLimitMs = 60_000;

type Recording = { stream?: MediaStream; recorder?: MediaRecorder; timer?: number };

function release(recording: Recording) {
  window.clearTimeout(recording.timer);
  if (recording.recorder?.state === "recording") recording.recorder.stop();
  recording.stream?.getTracks().forEach((track) => track.stop());
}

export async function toWave(audio: Blob): Promise<Blob> {
  const context = new AudioContext();
  try {
    const decoded = await context.decodeAudioData(await audio.arrayBuffer());
    const sampleRate = 16_000;
    const offline = new OfflineAudioContext(1, Math.max(1, Math.ceil(decoded.duration * sampleRate)), sampleRate);
    const input = offline.createBufferSource();
    input.buffer = decoded;
    input.connect(offline.destination);
    input.start();
    const samples = (await offline.startRendering()).getChannelData(0);
    const wave = new DataView(new ArrayBuffer(44 + samples.length * 2));
    for (const [offset, label] of [[0, "RIFF"], [8, "WAVE"], [12, "fmt "], [36, "data"]] as const) {
      for (let index = 0; index < label.length; index += 1) wave.setUint8(offset + index, label.charCodeAt(index));
    }
    wave.setUint32(4, wave.byteLength - 8, true);
    wave.setUint32(16, 16, true);
    wave.setUint16(20, 1, true);
    wave.setUint16(22, 1, true);
    wave.setUint32(24, sampleRate, true);
    wave.setUint32(28, sampleRate * 2, true);
    wave.setUint16(32, 2, true);
    wave.setUint16(34, 16, true);
    wave.setUint32(40, samples.length * 2, true);
    for (const [index, sample] of samples.entries()) {
      wave.setInt16(44 + index * 2, Math.max(-1, Math.min(1, sample)) * 32767, true);
    }
    return new Blob([wave.buffer], { type: "audio/wav" });
  } finally {
    await context.close();
  }
}

export function EnglishAudioRecorder({ disabled, onBusyChange, onFile, onError }: {
  disabled: boolean;
  onBusyChange: (busy: boolean) => void;
  onFile: (file: File) => void;
  onError: (message: string) => void;
}) {
  const session = useRef<Recording | null>(null);
  const [state, setState] = useState<"idle" | "permission" | "recording" | "processing">("idle");

  useEffect(() => () => {
    const recording = session.current;
    session.current = null;
    if (recording) {
      release(recording);
      onBusyChange(false);
    }
  }, [onBusyChange]);

  function finish(recording: Recording) {
    if (session.current !== recording) return;
    session.current = null;
    release(recording);
    setState("idle");
    onBusyChange(false);
  }

  async function start() {
    if (session.current || disabled) return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      onError("当前浏览器无法录音，可以上传已有的音频文件。");
      return;
    }
    const mimeType = recordingFormats.find((type) => MediaRecorder.isTypeSupported(type));
    if (!mimeType) {
      onError("当前浏览器的录音格式暂不支持，可以上传已有的音频文件。");
      return;
    }
    const recording: Recording = {};
    session.current = recording;
    setState("permission");
    onBusyChange(true);
    onError("");
    try {
      recording.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (session.current !== recording) {
        release(recording);
        return;
      }
      const recorder = new MediaRecorder(recording.stream, { mimeType });
      recording.recorder = recorder;
      const chunks: Blob[] = [];
      recorder.ondataavailable = ({ data }) => { if (data.size) chunks.push(data); };
      recorder.onerror = () => {
        if (session.current !== recording) return;
        finish(recording);
        onError("录音未完成，请重试或上传已有音频。");
      };
      recorder.onstop = async () => {
        if (session.current !== recording) return;
        release(recording);
        setState("processing");
        try {
          if (!chunks.length) throw new Error("empty recording");
          const blob = new Blob(chunks, { type: recorder.mimeType || mimeType });
          const output = mimeType === "audio/mp4" ? await toWave(blob) : blob;
          const extension = mimeType === "audio/mp4" ? "wav" : mimeType.includes("webm") ? "webm" : "ogg";
          if (session.current === recording) onFile(new File([output], `英语录音.${extension}`, { type: output.type }));
        } catch {
          if (session.current === recording) onError("无法读取这段录音，请重录或上传已有音频。");
        } finally {
          finish(recording);
        }
      };
      recorder.start();
      setState("recording");
      recording.timer = window.setTimeout(() => { if (recorder.state === "recording") recorder.stop(); }, recordingLimitMs);
    } catch (error) {
      if (session.current !== recording) return;
      finish(recording);
      onError(error instanceof DOMException && error.name === "NotAllowedError"
        ? "浏览器未允许使用麦克风。可以修改麦克风权限，或上传已有的音频文件。"
        : "无法打开麦克风，请检查输入设备，或上传已有的音频文件。");
    }
  }

  return <>
    <button className="secondary english-record-button" type="button" disabled={disabled || state === "permission" || state === "processing"}
      onClick={() => state === "recording" ? session.current?.recorder?.stop() : void start()}>
      {state === "recording" ? "结束录音" : state === "permission" ? "等待麦克风权限…" : state === "processing" ? "正在处理录音…" : "录制英语"}
    </button>
    {state === "recording" && <span className="profile-muted english-record-status" role="status">录音中 · 最长 60 秒</span>}
  </>;
}
