import { recordingFormats, toWave } from "./EnglishAudioRecorder";
import { closedMouth, type MouthWeights } from "./interviewerFace";

const tickMs = 100;
const maxAnswerMs = 60_000;
const speechWindow = .024;
const breathLead = .16;

type Gesture = "inhale" | "emphasis" | "release";
type InterviewMotion = Record<Gesture, number>;
type MotionCue = { gesture: Gesture; start: number; peak: number; end: number };
const still: InterviewMotion = { inhale: 0, emphasis: 0, release: 0 };

export type SpeechMeasure = { seconds: number; pauses: number; speechSeconds: number; volumeVariation: number | null };
export type InterviewRecording = { audio: File; snapshot: Blob | null; measure: SpeechMeasure };
export type ActiveRecording = { result: Promise<InterviewRecording | null>; stop: () => void; discard: () => void };

function rms(analyser: AnalyserNode, samples: Float32Array<ArrayBuffer>) {
  analyser.getFloatTimeDomainData(samples);
  return Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
}

function bandPower(spectrum: Float32Array, binHz: number, low: number, high: number) {
  let total = 0;
  const start = Math.ceil(low / binHz);
  const end = Math.min(spectrum.length, Math.ceil(high / binHz));
  for (let bin = start; bin < end; bin += 1) total += 10 ** (spectrum[bin] / 10);
  return total / (end - start);
}

function speechLevels(buffer: AudioBuffer) {
  const levels: number[] = [];
  const channels = Array.from({ length: buffer.numberOfChannels }, (_, index) => buffer.getChannelData(index));
  const windowSize = Math.round(buffer.sampleRate * speechWindow);
  for (let start = 0; start < buffer.length; start += windowSize) {
    const end = Math.min(start + windowSize, buffer.length);
    let power = 0;
    for (const samples of channels) {
      for (let index = start; index < end; index += 1) power += samples[index] * samples[index];
    }
    levels.push(Math.sqrt(power / ((end - start) * channels.length)));
  }
  return levels;
}

function speechGestures(levels: number[], reference: number) {
  const cues: MotionCue[] = [];
  let previousVoice = -Infinity;
  let phraseStart = -Infinity;
  let previousAccent = -Infinity;
  for (const [index, level] of levels.entries()) {
    if (level < reference * .18) continue;
    const time = index * speechWindow;
    if (time - previousVoice > .24) {
      phraseStart = time;
      cues.push({ gesture: "inhale", start: time - breathLead, peak: time + .02, end: time + .30 });
      if (previousVoice >= 0 && time - previousVoice > .40) {
        cues.push({ gesture: "release", start: previousVoice - .04, peak: previousVoice + .13, end: previousVoice + .33 });
      }
    }
    // Pick only spaced stress peaks, so the head and shoulders don't bob on every syllable.
    if (time - phraseStart > .13 && time - previousAccent > .85 &&
      level >= reference * .9 && level >= (levels[index - 1] ?? 0) && level >= (levels[index + 1] ?? 0)) {
      cues.push({ gesture: "emphasis", start: time - .08, peak: time + .08, end: time + .35 });
      previousAccent = time;
    }
    previousVoice = time;
  }
  if (previousVoice >= 0) {
    cues.push({ gesture: "release", start: previousVoice - .05, peak: previousVoice + .12, end: previousVoice + .35 });
  }
  return cues;
}

function motionAt(cues: MotionCue[], time: number): InterviewMotion {
  const motion = { ...still };
  for (const { gesture, start, peak, end } of cues) {
    if (time <= start || time >= end) continue;
    const progress = time < peak ? (time - start) / (peak - start) : (end - time) / (end - peak);
    motion[gesture] = Math.max(motion[gesture], progress * progress * (3 - 2 * progress));
  }
  return motion;
}

function snapshot(video: HTMLVideoElement | null): Promise<Blob | null> {
  if (!video?.videoWidth) return Promise.resolve(null);
  const canvas = document.createElement("canvas");
  canvas.width = Math.min(480, video.videoWidth);
  canvas.height = Math.round(canvas.width * video.videoHeight / video.videoWidth);
  const context = canvas.getContext("2d");
  if (!context) return Promise.resolve(null);
  context.drawImage(video, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.75));
}

export async function playInterviewer(
  audio: Blob, context: AudioContext, signal: AbortSignal, animate: (mouth: MouthWeights, motion: InterviewMotion) => void,
) {
  await context.resume();
  const buffer = await context.decodeAudioData(await audio.arrayBuffer());
  signal.throwIfAborted();
  // Calibrate to the recorded question so quieter voices can make the same clear vowel shapes.
  const levels = speechLevels(buffer);
  const sorted = levels.slice().sort((left, right) => left - right);
  const referenceLevel = Math.max(.004, sorted[Math.floor((sorted.length - 1) * .82)] ?? 0);
  const silenceLevel = Math.max(.0014, referenceLevel * .075);
  const gestures = speechGestures(levels, referenceLevel);
  const track = context.createBufferSource();
  track.buffer = buffer;
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  analyser.smoothingTimeConstant = .26;
  const values = new Float32Array(analyser.fftSize);
  const spectrum = new Float32Array(analyser.frequencyBinCount);
  const binHz = context.sampleRate / analyser.fftSize;
  track.connect(analyser).connect(context.destination);
  let mouth = closedMouth;
  let lastFrameTime = 0;
  let animationFrame = 0;
  const startsAt = context.currentTime + breathLead;
  function animateInterviewer(now: number) {
    analyser.getFloatFrequencyData(spectrum);
    const lowerVowel = bandPower(spectrum, binHz, 650, 1340);
    const higherVowel = bandPower(spectrum, binHz, 1450, 2650);
    const frontRatio = higherVowel / (lowerVowel + higherVowel + 1e-10);
    const consonant = bandPower(spectrum, binHz, 3100, 5700) / (lowerVowel + higherVowel + 1e-10);
    const level = Math.min(1, Math.max(0, (rms(analyser, values) - silenceLevel) / (referenceLevel - silenceLevel)));
    const frication = Math.min(1, Math.max(0, (consonant - .28) / .8));
    const sound = level ** .72 * (1 - .48 * frication);
    const rounded = Math.max(0, .68 - frontRatio * 1.35);
    const spread = Math.max(0, frontRatio * 1.1 - .43);
    const labiodental = sound * frication * .62;
    const vowel = sound - labiodental;
    const opening = Math.min(1, Math.max(0, (vowel - .28) / .54));
    const open = vowel * opening * (1 - .22 * (rounded + spread));
    const transition = vowel - open;
    const target: MouthWeights = [
      1 - sound, open, transition * rounded, transition * spread, transition * (1 - rounded - spread), labiodental,
    ];
    const elapsed = lastFrameTime ? Math.min(now - lastFrameTime, 45) : 16;
    const openingJaw = target[1] > mouth[1] || target[0] < mouth[0];
    const blend = 1 - Math.exp(-elapsed / (openingJaw ? 19 : 44));
    mouth = [
      mouth[0] + (target[0] - mouth[0]) * blend,
      mouth[1] + (target[1] - mouth[1]) * blend,
      mouth[2] + (target[2] - mouth[2]) * blend,
      mouth[3] + (target[3] - mouth[3]) * blend,
      mouth[4] + (target[4] - mouth[4]) * blend,
      mouth[5] + (target[5] - mouth[5]) * blend,
    ];
    lastFrameTime = now;
    animate(mouth, motionAt(gestures, context.currentTime - startsAt));
    animationFrame = window.requestAnimationFrame(animateInterviewer);
  }
  const stop = () => track.stop();
  try {
    await new Promise<void>((resolve) => {
      track.onended = () => resolve();
      track.start(startsAt);
      animationFrame = window.requestAnimationFrame(animateInterviewer);
      signal.addEventListener("abort", stop, { once: true });
    });
  } finally {
    signal.removeEventListener("abort", stop);
    window.cancelAnimationFrame(animationFrame);
    track.disconnect();
    analyser.disconnect();
    animate(closedMouth, still);
  }
}

export function recordInterview(
  stream: MediaStream, context: AudioContext, camera: HTMLVideoElement | null,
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
  let frame: Promise<Blob | null> | null = null;
  let pauses = 0;
  let discarded = false;
  let lastVoice = 0;
  const started = performance.now();
  const stop = () => { if (recorder.state === "recording") recorder.stop(); };

  const interval = window.setInterval(() => {
    const now = performance.now();
    const level = rms(analyser, values);
    if (level > 0.022) {
      if (lastVoice && now - lastVoice > 650) pauses += 1;
      lastVoice = now;
      volumes.push(level);
      if (camera && !frame && volumes.length >= 8) frame = snapshot(camera);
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
        const recorded = new Blob(chunks, { type: mimeType });
        const audio = mimeType === "audio/mp4" ? await toWave(recorded) : recorded;
        const extension = mimeType === "audio/mp4" ? "wav" : mimeType.includes("webm") ? "webm" : "ogg";
        const sorted = volumes.slice().sort((left, right) => left - right);
        const quiet = sorted[Math.floor(sorted.length * 0.2)];
        const louder = sorted[Math.floor(sorted.length * 0.8)];
        resolve({
          audio: new File([audio], `interview.${extension}`, { type: audio.type }),
          snapshot: await frame,
          measure: {
            seconds: Math.max(0.1, (performance.now() - started) / 1000),
            speechSeconds: volumes.length * tickMs / 1000,
            pauses,
            volumeVariation: quiet && sorted.length >= 10 ? Math.round(20 * Math.log10(louder / quiet)) : null,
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
