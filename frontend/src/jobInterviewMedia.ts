import { recordingFormats, toWave } from "./EnglishAudioRecorder";
import { closedMouth, type MouthWeights } from "./interviewerFace";
import type { InterviewFrameSource } from "./interviewerMotion";
import { makeVisemeSampler, planVisemes } from "./speechVisemes";

const tickMs = 100;
const maxAnswerMs = 60_000;
const speechWindowSeconds = .024;
const visemeAttackMs = 18;
const visemeReleaseMs = 45;
const accentLookback = .200;
const accentSpacing = .35;
const accentRatio = 1.3;

export type InterviewVoiceClip = { audio: Blob; text: string; visemes?: ReturnType<typeof planVisemes>; sentenceEnds?: number[] };
type PlaybackBehavior = { subscribeFrame: InterviewFrameSource; sentenceEnd: () => void };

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

function voiceLevels(buffer: AudioBuffer) {
  const levels: number[] = [];
  const channel = buffer.getChannelData(0);
  const frameSize = Math.round(buffer.sampleRate * speechWindowSeconds);
  for (let start = 0; start < channel.length; start += frameSize) {
    const end = Math.min(start + frameSize, channel.length);
    let power = 0;
    for (let index = start; index < end; index += 1) power += channel[index] ** 2;
    levels.push(Math.sqrt(power / (end - start)));
  }
  return levels;
}

function accentTiming(levels: number[], reference: number) {
  const accents: { time: number; strength: number }[] = [];
  const wholeWindows = Math.floor(accentLookback / speechWindowSeconds);
  const partialWindow = accentLookback / speechWindowSeconds - wholeWindows;
  let previousAccent = -Infinity;
  let sum = 0;
  for (const [index, level] of levels.entries()) {
    const outside = index - wholeWindows - 1;
    const windows = Math.min(index, wholeWindows) + (outside >= 0 ? partialWindow : 0);
    const mean = (sum + (levels[outside] ?? 0) * partialWindow) / Math.max(1, windows);
    const time = index * speechWindowSeconds;
    if (index > 0 && index + 1 < levels.length && level >= reference * .3 && level > mean * accentRatio
      && level > levels[index - 1] && level >= levels[index + 1] && time - previousAccent >= accentSpacing) {
      previousAccent = time;
      accents.push({ time, strength: Math.min(1, level / reference) });
    }
    sum += level - (levels[index - wholeWindows] ?? 0);
  }
  return accents;
}

function bandPower(spectrum: Float32Array, binHz: number, low: number, high: number) {
  let total = 0;
  const start = Math.ceil(low / binHz);
  const end = Math.min(spectrum.length, Math.ceil(high / binHz));
  for (let bin = start; bin < end; bin += 1) total += 10 ** (spectrum[bin] / 10);
  return total / Math.max(1, end - start);
}

export async function playInterviewVoice(
  clip: Blob | InterviewVoiceClip, context: AudioContext, signal: AbortSignal, paint: (mouth: MouthWeights) => void,
  accent?: (strength: number) => void,
  behavior?: PlaybackBehavior,
) {
  await context.resume();
  const audio = clip instanceof Blob ? clip : clip.audio;
  const buffer = await context.decodeAudioData(await audio.arrayBuffer());
  signal.throwIfAborted();
  if (!(clip instanceof Blob) && !clip.visemes) {
    clip.sentenceEnds = [];
    clip.visemes = planVisemes(clip.text, buffer.duration, clip.sentenceEnds);
  }
  const plan = clip instanceof Blob ? undefined : clip.visemes;
  const sentenceEnds = clip instanceof Blob ? [] : clip.sentenceEnds ?? [];
  const sampleViseme = plan?.length ? makeVisemeSampler(plan) : undefined;
  const levels = voiceLevels(buffer);
  const sorted = levels.slice().sort((left, right) => left - right);
  const speechLevel = Math.max(.003, sorted[Math.floor((sorted.length - 1) * .82)] ?? 0);
  const silentLevel = Math.max(.0004, speechLevel * .07);
  const noiseFloor = sorted[Math.floor((sorted.length - 1) * .2)] ?? 0;
  const visemeSilence = Math.max(silentLevel, Math.min(speechLevel * .22, noiseFloor * 2));
  const accents = accent ? accentTiming(levels, speechLevel) : [];
  let nextAccent = 0;
  let nextSentence = 0;
  const track = context.createBufferSource();
  track.buffer = buffer;
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  analyser.smoothingTimeConstant = .36;
  track.connect(analyser).connect(context.destination);

  const samples = new Float32Array(analyser.fftSize);
  const spectrum = new Float32Array(analyser.frequencyBinCount);
  const binHz = context.sampleRate / analyser.fftSize;
  let weights: MouthWeights = closedMouth;
  let animationFrame = 0;
  let unsubscribeFrame: (() => void) | undefined;
  let previousTime = 0;
  const startsAt = context.currentTime + .04;

  function readFrication(vowelPower: number) {
    const noise = bandPower(spectrum, binHz, 3100, 5500) / vowelPower;
    return Math.min(1, Math.max(0, (noise - .26) / .9));
  }

  function visemeFrication() {
    analyser.getFloatFrequencyData(spectrum);
    const vowelPower = bandPower(spectrum, binHz, 630, 1340) + bandPower(spectrum, binHz, 1450, 2650) + 1e-10;
    return readFrication(vowelPower);
  }

  function energyTarget(level: number): MouthWeights {
    analyser.getFloatFrequencyData(spectrum);
    const lowVowel = bandPower(spectrum, binHz, 630, 1340);
    const highVowel = bandPower(spectrum, binHz, 1450, 2650);
    const vowelPower = lowVowel + highVowel + 1e-10;
    const front = highVowel / vowelPower;
    const speaking = level ** .68 * (1 - .46 * readFrication(vowelPower));
    const rounded = Math.min(.7, Math.max(0, .65 - front * 1.3));
    const spread = Math.min(.56, Math.max(0, front * 1.13 - .46));
    const open = speaking * Math.min(1, Math.max(0, (speaking - .23) / .66)) * (1 - .33 * rounded);
    const remaining = speaking - open;
    return [1 - speaking, open, remaining * rounded, remaining * spread, remaining * (1 - rounded - spread)];
  }

  function animate(now: number) {
    if (signal.aborted) return;
    const elapsed = previousTime ? Math.min(70, now - previousTime) : 17;
    if (elapsed >= 13) {
      const time = context.currentTime - startsAt;
      while (nextAccent < accents.length && time >= accents[nextAccent].time) {
        const cue = accents[nextAccent++];
        if (time - cue.time <= .12) accent?.(cue.strength);
      }
      while (nextSentence < sentenceEnds.length && time >= sentenceEnds[nextSentence]) {
        if (time - sentenceEnds[nextSentence++] <= .12) behavior?.sentenceEnd();
      }
      const level = Math.min(1, Math.max(0, (rms(analyser, samples) - silentLevel) / (speechLevel - silentLevel)));
      const target = sampleViseme
        ? (levels[Math.floor(time / speechWindowSeconds)] ?? 0) <= visemeSilence
          ? closedMouth : sampleViseme(time, level, visemeFrication)
        : energyTarget(level);
      if (sampleViseme && target[0] === 1) {
        weights = closedMouth;
      } else {
        const opening = target[0] < weights[0] || target[1] > weights[1];
        const timeConstant = sampleViseme ? (opening ? visemeAttackMs : visemeReleaseMs) : (opening ? 24 : 62);
        const blend = 1 - Math.exp(-elapsed / timeConstant);
        weights = [
          weights[0] + (target[0] - weights[0]) * blend,
          weights[1] + (target[1] - weights[1]) * blend,
          weights[2] + (target[2] - weights[2]) * blend,
          weights[3] + (target[3] - weights[3]) * blend,
          weights[4] + (target[4] - weights[4]) * blend,
        ];
      }
      paint(weights);
      previousTime = now;
    }
    if (!behavior) animationFrame = window.requestAnimationFrame(animate);
  }

  function stopFrames() {
    unsubscribeFrame?.();
    unsubscribeFrame = undefined;
    if (!behavior) window.cancelAnimationFrame(animationFrame);
  }

  const stop = () => {
    stopFrames();
    track.stop();
  };
  try {
    await new Promise<void>((resolve) => {
      track.onended = () => resolve();
      track.start(startsAt);
      if (behavior) unsubscribeFrame = behavior.subscribeFrame(animate);
      else animationFrame = window.requestAnimationFrame(animate);
      signal.addEventListener("abort", stop, { once: true });
    });
  } finally {
    signal.removeEventListener("abort", stop);
    stopFrames();
    track.disconnect();
    analyser.disconnect();
    paint(closedMouth);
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
