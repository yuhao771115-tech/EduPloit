import { recordingFormats, toWave } from "./EnglishAudioRecorder";

const tickMs = 100;
const maxAnswerMs = 60_000;
export type SpeechMeasure = {
  seconds: number;
  pauses: number;
  speechSeconds: number;
  speechSpanSeconds: number;
  onsetSeconds: number | null;
  volumeVariation: number | null;
  pitchVariation: number | null;
};
type AnswerFrame = { second: number; image: Blob };
export type InterviewRecording = { audio: File; measure: SpeechMeasure; frames: AnswerFrame[] };
export type ActiveRecording = { result: Promise<InterviewRecording | null>; stop: () => void; discard: () => void };

function rms(analyser: AnalyserNode, samples: Float32Array<ArrayBuffer>) {
  analyser.getFloatTimeDomainData(samples);
  return Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
}

export async function playInterviewVoice(
  audio: Blob, context: AudioContext, signal: AbortSignal,
  { onStart, onLevel }: { onStart: () => void; onLevel: (level: number) => void },
) {
  signal.throwIfAborted();
  await context.resume();
  const buffer = await context.decodeAudioData(await audio.arrayBuffer());
  signal.throwIfAborted();

  const source = context.createBufferSource();
  source.buffer = buffer;
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  source.connect(analyser).connect(context.destination);

  const samples = new Float32Array(analyser.fftSize);
  let frame = 0;
  function updateLevel() {
    onLevel(Math.min(1, rms(analyser, samples) * 7));
    frame = requestAnimationFrame(updateLevel);
  }
  const stop = () => source.stop();
  try {
    await new Promise<void>((resolve) => {
      source.onended = () => resolve();
      source.start();
      signal.addEventListener("abort", stop, { once: true });
      onStart();
      updateLevel();
    });
    signal.throwIfAborted();
  } finally {
    cancelAnimationFrame(frame);
    onLevel(0);
    signal.removeEventListener("abort", stop);
    source.onended = null;
    source.disconnect();
    analyser.disconnect();
  }
}

function frameSnapshot(camera: HTMLVideoElement, second: number): Promise<AnswerFrame | null> {
  if (!camera.videoWidth || camera.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) return Promise.resolve(null);
  const canvas = document.createElement("canvas");
  canvas.width = Math.min(480, camera.videoWidth);
  canvas.height = Math.round(canvas.width * camera.videoHeight / camera.videoWidth);
  const context = canvas.getContext("2d");
  if (!context) return Promise.resolve(null);
  context.drawImage(camera, 0, 0, canvas.width, canvas.height);
  return new Promise(resolve => canvas.toBlob((image) => resolve(image && { second, image }), "image/jpeg", .72));
}

function voicePitch(samples: Float32Array, sampleRate: number): number | null {
  // Compare nearby cycles of the waveform at a lower sample rate. Keep only clear voiced peaks.
  const step = Math.max(1, Math.floor(sampleRate / 12_000));
  const rate = sampleRate / step;
  const minimum = Math.round(rate / 450);
  const maximum = Math.round(rate / 75);
  const length = Math.min(192, Math.floor(samples.length / step) - maximum);
  let previous = 0;
  let rising = false;
  for (let lag = minimum; lag <= maximum; lag += 1) {
    let correlation = 0;
    let base = 0;
    let shifted = 0;
    for (let i = 0; i < length; i += 1) {
      const left = samples[i * step];
      const right = samples[(i + lag) * step];
      correlation += left * right;
      base += left * left;
      shifted += right * right;
    }
    const value = correlation / Math.sqrt(base * shifted + 1e-12);
    if (rising && value < previous && previous >= .78) return rate / (lag - 1);
    rising = value > previous;
    previous = value;
  }
  return null;
}

function percentileRange(samples: number[], minimumCount: number) {
  if (samples.length < minimumCount) return null;
  const sorted = samples.slice().sort((left, right) => left - right);
  return sorted[Math.floor(sorted.length * .8)] / sorted[Math.floor(sorted.length * .2)];
}

export function recordInterview(
  stream: MediaStream, context: AudioContext, camera: HTMLVideoElement | null = null,
): ActiveRecording {
  if (typeof MediaRecorder === "undefined" || !stream.getAudioTracks().some((track) => track.readyState === "live")) {
    throw new Error("麦克风不可用，请检查设备后重新进入面试。");
  }
  const mimeType = recordingFormats.find((type) => MediaRecorder.isTypeSupported(type));
  if (!mimeType) throw new Error("当前浏览器不支持面试录音，请使用最新版 Edge 或 Chrome。");
  const audioStream = new MediaStream(stream.getAudioTracks());
  const recorder = new MediaRecorder(audioStream, { mimeType });
  const microphone = context.createMediaStreamSource(audioStream);
  const analyser = context.createAnalyser();
  microphone.connect(analyser);
  const values = new Float32Array(analyser.fftSize);
  const chunks: Blob[] = [];
  const volumes: number[] = [];
  const pitches: number[] = [];
  const frameSamples: Promise<AnswerFrame | null>[] = [];
  let pauses = 0;
  let discarded = false;
  let lastVoice = 0;
  let firstVoice = 0;
  let lastFrameAt = 0;
  const started = performance.now();
  const stop = () => { if (recorder.state === "recording") recorder.stop(); };

  const interval = window.setInterval(() => {
    const now = performance.now();
    const level = rms(analyser, values);
    if (level > 0.022) {
      if (!firstVoice) firstVoice = now;
      if (lastVoice && now - lastVoice > 650) pauses += 1;
      lastVoice = now;
      volumes.push(level);
      const pitch = voicePitch(values, context.sampleRate);
      if (pitch !== null) pitches.push(pitch);
      if (camera && volumes.length >= 3 && (!lastFrameAt || now - lastFrameAt >= 1500) && frameSamples.length < 40) {
        frameSamples.push(frameSnapshot(camera, Math.min(60, (now - started) / 1000)));
        lastFrameAt = now;
      }
    }
    if (now - started >= maxAnswerMs || (volumes.length >= 4 && now - lastVoice >= 2500)) stop();
  }, tickMs);

  const cleanup = () => {
    window.clearInterval(interval);
    microphone.disconnect();
    analyser.disconnect();
  };
  const result = new Promise<InterviewRecording | null>((resolve, reject) => {
    recorder.ondataavailable = ({ data }) => { if (data.size) chunks.push(data); };
    recorder.onerror = () => {
      cleanup();
      reject(new Error("本轮录音未完成，请重录。"));
    };
    recorder.onstop = async () => {
      cleanup();
      if (discarded) return resolve(null);
      try {
        if (!chunks.length) throw new Error("没有录到声音，请检查麦克风或重录。");
        const endedAt = performance.now();
        if (camera && (!lastFrameAt || (endedAt - lastVoice <= 450 && endedAt - lastFrameAt >= 650))) {
          const last = Math.min(60, (endedAt - started) / 1000);
          frameSamples.push(frameSnapshot(camera, last));
        }
        const recorded = new Blob(chunks, { type: mimeType });
        const audio = mimeType === "audio/mp4" ? await toWave(recorded) : recorded;
        const extension = mimeType === "audio/mp4" ? "wav" : mimeType.includes("webm") ? "webm" : "ogg";
        const captured = (await Promise.all(frameSamples)).filter((frame) => frame !== null);
        const frames = captured.length <= 3 ? captured
          : [captured[0], captured[Math.floor(captured.length / 2)], captured[captured.length - 1]];
        const volume = percentileRange(volumes, 10);
        const pitch = percentileRange(pitches, 8);
        if (discarded) return resolve(null);
        resolve({
          audio: new File([audio], `interview.${extension}`, { type: audio.type }),
          frames,
          measure: {
            seconds: Math.min(90, Math.max(.1, (endedAt - started) / 1000)),
            speechSeconds: volumes.length * tickMs / 1000,
            speechSpanSeconds: firstVoice ? (lastVoice - firstVoice + tickMs) / 1000 : 0,
            pauses,
            onsetSeconds: firstVoice ? Math.min(60, (firstVoice - started) / 1000) : null,
            volumeVariation: volume === null ? null : Math.round(20 * Math.log10(volume)),
            pitchVariation: pitch === null ? null : Math.round(12 * Math.log2(pitch) * 10) / 10,
          },
        });
      } catch (error) {
        reject(error);
      }
    };
    try {
      recorder.start();
    } catch (error) {
      cleanup();
      reject(error);
    }
  });
  return { result, stop, discard: () => { discarded = true; stop(); } };
}
