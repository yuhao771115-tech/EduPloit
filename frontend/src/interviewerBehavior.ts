import { blinkAt } from "./interviewerFace";

export type InterviewerBehavior = "idle" | "listening" | "thinking" | "speaking" | "reacting";

const stateParameters = {
  idle: {
    motion: 1, pitch: 0, yaw: 1, blinkRate: 1, scanMin: 1200, scanMax: 3800,
    scanX: 1.5, scanY: 1, gazeX: 0, gazeY: 0, brow: 0, smile: 0, nod: 0, turn: 0,
  },
  listening: {
    motion: .75, pitch: .5, yaw: .5, blinkRate: 1.12, scanMin: 1800, scanMax: 4400,
    scanX: .75, scanY: .5, gazeX: 0, gazeY: 0, brow: 0, smile: 0, nod: 1, turn: 0,
  },
  thinking: {
    motion: .55, pitch: -.7, yaw: .3, blinkRate: .93, scanMin: 2500, scanMax: 5100,
    scanX: 0, scanY: 0, gazeX: -2, gazeY: -1.5, brow: .25, smile: -.05, nod: 0, turn: 2.2,
  },
  speaking: {
    motion: 1.25, pitch: 0, yaw: 1.1, blinkRate: 1, scanMin: 1600, scanMax: 4500,
    scanX: .15, scanY: .10, gazeX: 0, gazeY: 0, brow: 0, smile: 0, nod: 0, turn: 0,
  },
  reacting: {
    motion: .8, pitch: 0, yaw: .5, blinkRate: 1, scanMin: 1800, scanMax: 4400,
    scanX: 0, scanY: 0, gazeX: 0, gazeY: 0, brow: 0, smile: 0, nod: 0, turn: 0,
  },
} satisfies Record<InterviewerBehavior, Record<string, number>>;

const transitionMs = 200;
const blinkMeanMs = 4000;
const blinkSigma = .33;
const doubleBlinkChance = .12;
const scanTravelMs = 60;
const listeningNodMs = 760;
const reactionMs = 250;
const smileMs = 400;
const vowelBrowMs = 300;

function between(minimum: number, maximum: number) {
  return minimum + (maximum - minimum) * Math.random();
}

function blinkInterval(rate: number) {
  const normal = Math.sqrt(-2 * Math.log(Math.max(Number.EPSILON, Math.random()))) * Math.cos(2 * Math.PI * Math.random());
  const interval = blinkMeanMs * Math.exp(blinkSigma * normal - blinkSigma ** 2 / 2) / rate;
  return Math.max(2200, Math.min(7500, interval));
}

function smooth(progress: number) {
  const t = Math.max(0, Math.min(1, progress));
  return t * t * (3 - 2 * t);
}

function pulse(age: number, attack: number, duration: number) {
  return age < attack ? smooth(age / attack) : 1 - smooth((age - attack) / (duration - attack));
}

export function makeInterviewerBehavior() {
  let state: InterviewerBehavior = "idle";
  let changedAt = -Infinity;
  const values = { ...stateParameters.idle };
  const from = { ...values };
  const keys = Object.keys(values) as (keyof typeof values)[];
  const output = {
    motion: 1, pitch: 0, yaw: 1, nod: 0, turn: 0, brow: 0, browLift: 0, blink: 0, gazeX: 0, gazeY: 0, eyeX: 0, smile: 0,
  };
  let nextBlink = 0;
  let blinkStart = -Infinity;
  let blinkDuration = 0;
  let secondBlink = Infinity;
  let secondDuration = 0;
  let nextScan = 0;
  let scanStart = -Infinity;
  let scanHold = 0;
  let scanX = 0;
  let scanY = 0;
  let nextNod = Infinity;
  let nodStart = -Infinity;
  let nodDepth = 0;
  let reactionAt = -Infinity;
  let reactionFrom = 0;
  let smiledAt = -Infinity;
  let smileFrom = 0;
  let previousOpening = 0;
  let mouthTime = -Infinity;
  let vowelAt = -Infinity;
  let vowelFrom = 0;
  let vowelHeight = 0;
  let vowelArmed = true;

  function vowelBrow(now: number) {
    const age = now - vowelAt;
    return age < 70 ? vowelFrom + (vowelHeight - vowelFrom) * smooth(age / 70)
      : vowelHeight * pulse(age, 70, vowelBrowMs);
  }

  function mouthOpening(opening: number, now: number) {
    const elapsed = now - mouthTime;
    const change = opening - previousOpening;
    const speed = change / elapsed;
    previousOpening = opening;
    mouthTime = now;
    if (state !== "speaking" || opening < .12 || change < -.025) vowelArmed = true;
    if (state !== "speaking" || !vowelArmed || elapsed <= 0 || elapsed > 75
      || opening < .12 || change < .035 || speed < .003) return;
    vowelArmed = false;
    vowelFrom = vowelBrow(now);
    vowelHeight = Math.max(vowelFrom, Math.min(2, 1 + (speed - .003) * 180));
    vowelAt = now;
  }

  function reaction(now: number) {
    const age = now - reactionAt;
    return age < 75 ? reactionFrom + (1 - reactionFrom) * smooth(age / 75) : pulse(age, 75, reactionMs);
  }

  function smile(now: number) {
    const age = now - smiledAt;
    return (smileFrom + (1 - smileFrom) * smooth(age / 75)) * (1 - smooth((age - 290) / (smileMs - 290)));
  }

  function interpolate(now: number) {
    const progress = Math.max(0, Math.min(1, (now - changedAt) / transitionMs));
    const target = stateParameters[state];
    for (const key of keys) values[key] = from[key] + (target[key] - from[key]) * progress;
  }

  function setState(next: InterviewerBehavior, now = performance.now()) {
    if (next === "reacting") {
      reactionFrom = reaction(now);
      reactionAt = now;
    }
    if (state === next) return;
    interpolate(now);
    Object.assign(from, values);
    state = next;
    changedAt = now;
    nextNod = next === "listening" ? now + between(2000, 4000) : Infinity;
  }

  let previousYaw = 0;
  let yawSpeed = 0;

  function sample(now: number, headYaw = 0) {
    interpolate(now);
    // Vestibulo-ocular reflex: irises counter the head turn so the gaze stays on the camera.
    // The eye atlas is at portrait scale, roughly 1.2 px of iris travel per degree of yaw.
    const counterGaze = state === "thinking" ? 0 : -headYaw * 1.2;
    const yawDelta = headYaw - previousYaw;
    previousYaw = headYaw;
    yawSpeed = yawSpeed * .85 + Math.abs(yawDelta) * .15;
    if (!nextBlink) nextBlink = now + blinkInterval(values.blinkRate);
    if (!nextScan) nextScan = now + between(values.scanMin, values.scanMax);
    // People blink as the head starts to move; pull the next blink forward when a turn begins.
    if (yawSpeed > .045 && nextBlink - now > 900 && now - blinkStart > 1400 && Math.random() < .06) nextBlink = now;
    if (now >= nextBlink) {
      blinkStart = now;
      blinkDuration = between(150, 220);
      secondBlink = Math.random() < doubleBlinkChance ? now + blinkDuration + between(90, 140) : Infinity;
      secondDuration = Number.isFinite(secondBlink) ? between(150, 220) : 0;
      nextBlink = now + blinkInterval(values.blinkRate);
    }
    const firstBlink = blinkAt(now - blinkStart, blinkDuration);
    const followUp = .85 * blinkAt(now - secondBlink, secondDuration);
    if (now >= nextScan) {
      scanStart = now;
      scanHold = between(200, 800);
      scanX = between(-1, 1);
      scanY = between(-1, 1);
      nextScan = now + between(values.scanMin, values.scanMax);
    }
    const scanAge = now - scanStart;
    const glance = smooth(scanAge / scanTravelMs) * (1 - smooth((scanAge - scanTravelMs - scanHold) / scanTravelMs));
    if (now >= nextNod) {
      nodStart = now;
      nodDepth = between(1.6, 2.6);
      nextNod = now + between(2000, 4000);
    }
    output.motion = values.motion;
    output.pitch = values.pitch;
    output.yaw = values.yaw;
    output.turn = values.turn;
    output.nod = values.nod * nodDepth * pulse(now - nodStart, 290, listeningNodMs);
    output.brow = Math.min(1, values.brow + .42 * reaction(now));
    output.browLift = vowelBrow(now);
    output.blink = Math.max(firstBlink, followUp);
    output.gazeX = values.gazeX + values.scanX * scanX * glance;
    output.gazeY = values.gazeY + values.scanY * scanY * glance;
    output.eyeX = output.gazeX + counterGaze;
    output.smile = values.smile + .1 * smile(now);
    return output;
  }

  return {
    setState,
    sample,
    getState: () => state,
    mouthOpening,
    sentenceEnd: (now = performance.now()) => {
      if (state !== "speaking") return;
      smileFrom = smile(now);
      smiledAt = now;
    },
  };
}
