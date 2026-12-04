import type { HeadPose, InterviewerWarp } from "./interviewerWarp";

type AccentSource = (listener: (strength: number) => void) => () => void;
export type InterviewFrameSource = (tick: (now: number) => void) => () => void;
export type MotionLayer = { motion: number; pitch: number; yaw: number; nod: number; turn: number; gazeX: number };

const motionQuery = "(prefers-reduced-motion: reduce)";
const neutral: MotionLayer = { motion: 1, pitch: 0, yaw: 1, nod: 0, turn: 0, gazeX: 0 };
// Portrait pixels: the source image is 1536 px wide, about 2.5x the on-screen size.
const breathLift = 3.0;
const turnDegrees = 4.2;
const tiltDegrees = 1.5;
const driftPixels = 8;
const pitchDegrees = 1.6;
const tremorPixels = .9;
const tremorDegrees = .16;
const torsoFollow = .3;
const nodDownMs = 170;
const nodUpMs = 380;

// A critically damped spring: no overshoot, settles in ~4x the time constant.
type Spring = { value: number; velocity: number };
function springStep(spring: Spring, target: number, elapsed: number, periodMs: number, damping = 1) {
  const omega = (2 * Math.PI) / periodMs;
  const dt = Math.min(elapsed, 40);
  const accel = -2 * damping * omega * spring.velocity - omega * omega * (spring.value - target);
  spring.velocity += accel * dt;
  spring.value += spring.velocity * dt;
  return spring.value;
}

function between(min: number, max: number) {
  return min + (max - min) * Math.random();
}

function ease(progress: number) {
  const t = Math.max(0, Math.min(1, progress));
  return t * t * (3 - 2 * t);
}

// Pink-ish noise from three slow octaves. Phases randomised per start so two sessions never match.
function tremor(now: number, phases: number[]) {
  return .5 * Math.sin(now * .00042 + phases[0]) + .3 * Math.sin(now * .00113 + phases[1]) + .2 * Math.sin(now * .00271 + phases[2]);
}

export function makeInterviewerMotion(
  element: HTMLElement, subscribeAccent?: AccentSource, behavior?: (now: number, headYaw: number) => MotionLayer,
) {
  let frame: number | undefined;
  let unsubscribe: (() => void) | undefined;
  let warp: InterviewerWarp | null = null;
  let previous = 0;
  let breathStart = 0;
  let breathDuration = 0;
  let tremorX = [0, 0, 0];
  let tremorY = [0, 0, 0];
  let tremorRoll = [0, 0, 0];
  // Rest target the head holds between moves, re-chosen on a 1.4–3.6 s rhythm.
  let holdUntil = 0;
  let goalYaw = 0;
  let goalTilt = 0;
  let goalDx = 0;
  let goalDy = 0;
  let goalPitch = 0;
  let settleMs = 520;
  const springs = {
    dx: { value: 0, velocity: 0 }, dy: { value: 0, velocity: 0 }, yaw: { value: 0, velocity: 0 },
    pitch: { value: 0, velocity: 0 }, roll: { value: 0, velocity: 0 },
    hairDx: { value: 0, velocity: 0 }, hairYaw: { value: 0, velocity: 0 },
    torsoDx: { value: 0, velocity: 0 }, torsoDy: { value: 0, velocity: 0 },
  };
  const pose: HeadPose = {
    dx: 0, dy: 0, yaw: 0, pitch: 0, roll: 0, torsoDx: 0, torsoDy: 0, hairDx: 0, hairYaw: 0,
  };
  const accents: { start: number; depth: number }[] = [];
  const frameListeners = new Set<(now: number) => void>();
  const subscribeFrame: InterviewFrameSource = (tick) => {
    frameListeners.add(tick);
    return () => { frameListeners.delete(tick); };
  };

  function paintFallback() {
    const scale = 1 + 10 / Math.max(100, element.clientHeight);
    const screen = element.clientWidth / 1536;
    element.style.transform = `perspective(900px) translate(${(pose.dx * screen).toFixed(2)}px, ${(pose.dy * screen).toFixed(2)}px)`
      + ` rotateX(${(-pose.pitch).toFixed(3)}deg) rotateY(${pose.yaw.toFixed(3)}deg) rotate(${pose.roll.toFixed(3)}deg) scale(${scale})`;
  }

  function chooseGoal(now: number, layer: MotionLayer) {
    // Mostly alternate sides; sometimes return to centre; rarely stay put (a "beat" with no move).
    const roll = Math.random();
    const side = goalYaw > .6 ? -1 : goalYaw < -.6 ? 1 : Math.sign(between(-1, 1)) || 1;
    const reach = .35 + .65 * layer.yaw;
    if (roll < .18) {
      goalYaw = between(-.25, .25) * turnDegrees;
      goalTilt = between(-.3, .3) * tiltDegrees;
    } else {
      goalYaw = side * between(.45, 1) * turnDegrees * reach;
      goalTilt = -side * between(.1, 1) * tiltDegrees * (Math.random() < .7 ? 1 : -1);
    }
    goalDx = goalYaw / turnDegrees * driftPixels + between(-2, 2);
    goalDy = between(-2.5, 2.5) * layer.motion;
    goalPitch = between(-.6, 1) * pitchDegrees * layer.motion;
    settleMs = between(420, 760);
    holdUntil = now + settleMs + between(1300, 3400) / Math.max(.55, layer.yaw);
  }

  function draw(now: number) {
    for (const listener of frameListeners) listener(now);
    const layer = behavior?.(now, pose.yaw) ?? neutral;
    const elapsed = Math.max(0, now - previous);
    previous = now;

    if (now - breathStart >= breathDuration) {
      breathStart += breathDuration;
      breathDuration = between(4200, 5600);
      if (now - breathStart >= breathDuration) breathStart = now;
    }
    const breath = (1 - Math.cos(2 * Math.PI * (now - breathStart) / breathDuration)) / 2;
    if (now >= holdUntil) chooseGoal(now, layer);

    let accentDepth = 0;
    let remaining = 0;
    for (const accent of accents) {
      const age = now - accent.start;
      if (age >= nodDownMs + nodUpMs) continue;
      accents[remaining++] = accent;
      const amount = age < nodDownMs ? ease(age / nodDownMs) : 1 - ease((age - nodDownMs) / nodUpMs);
      accentDepth += accent.depth * amount;
    }
    accents.length = remaining;

    const motion = layer.motion;
    const tx = tremor(now, tremorX) * tremorPixels * motion;
    const ty = tremor(now, tremorY) * tremorPixels * .7 * motion;
    const tr = tremor(now, tremorRoll) * tremorDegrees * motion;
    const targetDx = goalDx * layer.yaw + layer.gazeX * 1.6;
    const targetDy = goalDy - breathLift * breath + accentDepth * 3.0 + layer.nod * 2.6;
    const targetYaw = goalYaw * layer.yaw + layer.turn;
    const targetPitch = goalPitch + accentDepth * 1.3 + layer.nod + layer.pitch;
    const targetRoll = goalTilt * layer.yaw;

    // The skull settles quickly; hair and torso follow with more mass and a hint of overshoot.
    pose.dx = springStep(springs.dx, targetDx, elapsed, settleMs) + tx;
    pose.dy = springStep(springs.dy, targetDy, elapsed, settleMs * .9) + ty;
    pose.yaw = springStep(springs.yaw, targetYaw, elapsed, settleMs) + tx * .12;
    pose.pitch = springStep(springs.pitch, targetPitch, elapsed, 300);
    pose.roll = springStep(springs.roll, targetRoll, elapsed, settleMs * 1.1) + tr;
    pose.hairDx = springStep(springs.hairDx, pose.dx, elapsed, settleMs * 1.45, .62) - pose.dx;
    pose.hairYaw = springStep(springs.hairYaw, pose.yaw, elapsed, settleMs * 1.45, .62) - pose.yaw;
    pose.torsoDx = springStep(springs.torsoDx, targetDx * torsoFollow, elapsed, settleMs * 1.6);
    pose.torsoDy = springStep(springs.torsoDy, -breathLift * .55 * breath + targetDy * torsoFollow * .5, elapsed, settleMs * 1.6);
    if (!(warp && warp.render(pose))) paintFallback();
    frame = window.requestAnimationFrame(draw);
  }

  function accent(strength: number) {
    if (frame === undefined || !Number.isFinite(strength) || strength <= 0) return;
    accents.push({ start: performance.now(), depth: between(.8, 1.3) * Math.min(1, strength) });
  }

  function reset() {
    for (const spring of Object.values(springs)) {
      spring.value = 0;
      spring.velocity = 0;
    }
    Object.assign(pose, { dx: 0, dy: 0, yaw: 0, pitch: 0, roll: 0, torsoDx: 0, torsoDy: 0, hairDx: 0, hairYaw: 0 });
    goalYaw = goalTilt = goalDx = goalDy = goalPitch = 0;
  }

  function start() {
    if (frame !== undefined || window.matchMedia(motionQuery).matches) return;
    const now = performance.now();
    previous = breathStart = now;
    breathDuration = between(4200, 5600);
    tremorX = [0, 0, 0].map(() => between(0, 2 * Math.PI));
    tremorY = [0, 0, 0].map(() => between(0, 2 * Math.PI));
    tremorRoll = [0, 0, 0].map(() => between(0, 2 * Math.PI));
    reset();
    holdUntil = now + between(600, 1500);
    frame = window.requestAnimationFrame(draw);
    unsubscribe = subscribeAccent?.(accent);
  }

  function stop() {
    if (frame === undefined) return;
    window.cancelAnimationFrame(frame);
    frame = undefined;
    unsubscribe?.();
    unsubscribe = undefined;
    accents.length = 0;
    element.style.removeProperty("transform");
    reset();
    warp?.render(pose);
  }

  return {
    start, stop, accent, subscribeFrame,
    running: () => frame !== undefined,
    attachWarp: (next: InterviewerWarp | null) => {
      warp = next;
      if (next) element.style.removeProperty("transform");
    },
  };
}
