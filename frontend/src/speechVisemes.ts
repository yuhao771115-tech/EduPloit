import { pinyin } from "pinyin-pro";
import type { MouthWeights } from "./interviewerFace";

export type Viseme = "closed" | "open" | "round" | "spread" | "soft" | "fricative";
type Shape = { viseme: Viseme; weight: number };
type Segment = Shape & { start: number; end: number };
type Syllable = { shapes: (Shape & { share: number })[]; units: number; pause: number };

const bilabials = new Set(["b", "p", "m"]);
const narrowInitials = new Set(["z", "c", "s", "zh", "ch", "sh", "j", "q", "x"]);
const segmentPause = .22;
const sentencePause = .36;
const halfTransition = .0375;
const closeLead = .040;
const openDelay = .020;

function vowelShape(final: string, tone: number, origin: string): Viseme {
  if (tone === 0 || tone === 5 || final === "er" || origin === "儿") return "soft";
  if (/^[uoüv]/.test(final) || final === "ao") return "round";
  if (/^[ie]/.test(final)) return "spread";
  if (final.startsWith("a")) return "open";
  return "soft";
}

export function planVisemes(text: string, durationSeconds: number, sentenceEnds?: number[]): Segment[] {
  if (!Number.isFinite(durationSeconds) || durationSeconds <= 0 || !text.trim()) return [];
  const sounds = pinyin(text, { type: "all", toneType: "none" });
  if (!sounds.some(({ isZh }) => isZh)) {
    for (const match of text.matchAll(/[.?!]+(?=\s|$)/g)) {
      sentenceEnds?.push(Math.min(durationSeconds - Math.min(.08, durationSeconds),
        durationSeconds * (match.index + match[0].length) / text.length));
    }
    return [];
  }
  const syllables: Syllable[] = [];
  for (const { origin, initial, final, num, isZh } of sounds) {
    if (!isZh && !/[\p{L}\p{N}]/u.test(origin)) {
      const previous = syllables.at(-1);
      if (previous && /[，、；：,;:。？！.!?]/.test(origin)) {
        const pause = /[。？！.!?]/.test(origin) ? sentencePause : segmentPause;
        previous.pause = Math.max(previous.pause, pause);
      }
      continue;
    }
    const units = num === 3 ? 1.25 : num === 4 ? .9 : 1;
    const weight = narrowInitials.has(initial) ? .85 : 1;
    const shapes: Syllable["shapes"] = [];
    const onset = bilabials.has(initial) ? .24 : initial === "f" ? .23 : 0;
    const vowel = isZh ? vowelShape(final, num, origin) : "soft";
    const tail = vowel !== "soft" && /n[g]?$/.test(final) ? .2 : 0;
    if (onset) shapes.push({ viseme: initial === "f" ? "fricative" : "closed", weight: 1, share: onset });
    shapes.push({ viseme: vowel, weight, share: 1 - onset - tail });
    if (tail) shapes.push({ viseme: "soft", weight, share: tail });
    syllables.push({ shapes, units, pause: 0 });
  }

  const totalUnits = syllables.reduce((sum, item) => sum + item.units, 0);
  const totalPause = syllables.reduce((sum, item) => sum + item.pause, 0);
  const unitSeconds = Math.max(durationSeconds * .55, durationSeconds - totalPause) / totalUnits;
  const scale = durationSeconds / (totalUnits * unitSeconds + totalPause);
  const plan: Segment[] = [];
  let start = 0;
  function append(viseme: Viseme, weight: number, seconds: number) {
    const end = start + seconds * scale;
    plan.push({ start, end, viseme, weight });
    start = end;
  }
  for (const { shapes, units, pause } of syllables) {
    for (const { viseme, weight, share } of shapes) append(viseme, weight, units * unitSeconds * share);
    if (pause === sentencePause) sentenceEnds?.push(start);
    if (pause) append("closed", 1, pause);
  }
  plan[plan.length - 1].end = durationSeconds;
  return plan;
}

function smoothStep(value: number) {
  const t = Math.max(0, Math.min(1, value));
  return t * t * (3 - 2 * t);
}

const poseSlot = { open: 1, round: 2, spread: 3, soft: 4, fricative: 4 } as const;
type MutableWeights = [number, number, number, number, number];

export function makeVisemeSampler(plan: readonly Segment[]) {
  let index = 0;
  const output: MutableWeights = [1, 0, 0, 0, 0];

  function add(shape: Shape, share: number, loudness: number, frication: number) {
    if (shape.viseme === "closed") return;
    const amplitude = shape.viseme === "open" ? .75 + .25 * loudness
      : shape.viseme === "fricative" ? .3 + .25 * frication : 1;
    const amount = shape.weight * share * amplitude;
    output[poseSlot[shape.viseme]] += amount;
    output[0] -= amount;
  }

  return (time: number, loudness: number, frication: () => number): MouthWeights => {
    output[0] = 1;
    output[1] = output[2] = output[3] = output[4] = 0;
    if (!plan.length || time < 0 || time >= plan[plan.length - 1].end) return output;
    while (index > 0 && time < plan[index].start) index -= 1;
    while (index + 1 < plan.length && time >= plan[index].end) index += 1;
    const current = plan[index];
    if (current.viseme === "closed") return output;

    let openness = 1;
    // A real closure overrides the interpolated shape, including neighboring short syllables.
    for (let i = index - 1; i >= 0 && time - plan[i].end < openDelay + halfTransition; i -= 1) {
      if (plan[i].viseme === "closed") {
        openness = smoothStep((time - plan[i].end - openDelay) / halfTransition);
        break;
      }
    }
    for (let i = index + 1; i < plan.length && plan[i].start - time < closeLead + halfTransition; i += 1) {
      if (plan[i].viseme === "closed") {
        openness = Math.min(openness, smoothStep((plan[i].start - closeLead - time) / halfTransition));
        break;
      }
    }
    if (!openness) return output;

    const previous = plan[index - 1];
    const next = plan[index + 1];
    const halfDuration = (current.end - current.start) / 2;
    const before = previous && Math.min(halfTransition, halfDuration, (previous.end - previous.start) / 2);
    const after = next && Math.min(halfTransition, halfDuration, (next.end - next.start) / 2);
    let adjacent: Segment | undefined;
    let mix = 0;
    if (before && previous.viseme !== "closed" && time < current.start + before) {
      adjacent = previous;
      mix = 1 - smoothStep((time - current.start + before) / (2 * before));
    } else if (after && next.viseme !== "closed" && time > current.end - after) {
      adjacent = next;
      mix = smoothStep((time - current.end + after) / (2 * after));
    }
    const noise = current.viseme === "fricative" || adjacent?.viseme === "fricative" ? frication() : 0;
    add(current, (1 - mix) * openness, loudness, noise);
    if (adjacent) add(adjacent, mix * openness, loudness, noise);
    return output;
  };
}
