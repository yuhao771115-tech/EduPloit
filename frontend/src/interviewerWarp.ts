import { interviewerPortrait } from "./interviewerFace";

export type HeadPose = {
  dx: number;
  dy: number;
  yaw: number;
  pitch: number;
  roll: number;
  torsoDx: number;
  torsoDy: number;
  // Extra displacement of the hanging hair relative to the skull, so it trails a turn.
  hairDx: number;
  hairYaw: number;
};

export type InterviewerWarp = {
  render: (pose: HeadPose) => boolean;
  resize: () => void;
  dispose: () => void;
};

export const restPose: Readonly<HeadPose> = {
  dx: 0, dy: 0, yaw: 0, pitch: 0, roll: 0, torsoDx: 0, torsoDy: 0, hairDx: 0, hairYaw: 0,
};

const weightsSource = new URL("./assets/job-interview/interviewer-weights.webp", import.meta.url).href;
const portraitSize = [1536, 1024] as const;
// Neck base in portrait pixels: the head rotates and shears about this point.
const pivot = [768, 634] as const;
// Face midline and half-width: yaw foreshortens one side of the face about this axis.
const faceAxisX = 772;
const faceHalfWidth = 230;
const pitchPixelsPerDegree = 2.6;

const vertexSource = `
attribute vec2 aPosition;
varying vec2 vUv;
void main() {
  vUv = vec2(aPosition.x * .5 + .5, .5 - aPosition.y * .5);
  gl_Position = vec4(aPosition, 0., 1.);
}`;

const fragmentSource = `
precision mediump float;
varying vec2 vUv;
uniform sampler2D uPortrait;
uniform sampler2D uWeights;
uniform sampler2D uMouth;
uniform sampler2D uEyes;
uniform vec2 uSize;
uniform vec2 uPivot;
uniform vec2 uFace;       // midline x, half width
uniform vec4 uHead;       // dx, dy, roll (rad), yaw (rad)
uniform vec4 uHeadExtra;  // pitch px, torso dx, torso dy, hair dx
uniform float uHairYaw;
uniform vec4 uMouthRect;
uniform vec4 uEyeRect;

vec3 patch(sampler2D image, vec4 rect, vec2 point, vec3 base) {
  vec2 local = (point - rect.xy) / rect.zw;
  if (local.x <= 0. || local.y <= 0. || local.x >= 1. || local.y >= 1.) return base;
  vec4 color = texture2D(image, local);
  return mix(base, color.rgb, color.a);
}

// Where a screen pixel of the head reads from in the rest portrait, for a given yaw.
vec2 headSource(vec2 point, float yaw, vec2 shift, float roll, float pitchPx) {
  vec2 fromPivot = point - uPivot;
  float c = cos(roll);
  float s = sin(roll);
  vec2 rotated = vec2(fromPivot.x * c - fromPivot.y * s, fromPivot.x * s + fromPivot.y * c) - fromPivot;
  float above = max(0., -fromPivot.y);
  float lift = clamp(above / uPivot.y, 0., 1.);
  // Yaw: shear the skull about the neck, then foreshorten the far side of the face about its midline.
  float shear = tan(yaw) * .22 * above;
  float side = clamp((point.x - uFace.x) / uFace.y, -1.3, 1.3);
  float squeeze = yaw * .55;                 // + yaw turns toward +x: far side is -x
  float stretch = 1. + squeeze * side;       // near side >1 (sample closer => stretched), far side <1
  float faceBand = smoothstep(1.35, .55, abs(side)) * lift;
  float foreshorten = (point.x - uFace.x) * (1. / stretch - 1.) * faceBand;
  vec2 head = rotated + shift + vec2(shear + foreshorten, pitchPx * (.45 + .55 * lift));
  return point - head;
}

void main() {
  vec2 point = vUv * uSize;
  vec3 weight = texture2D(uWeights, vUv).rgb;
  float head = weight.r;
  float torso = weight.g;
  float hair = weight.b * head;
  vec2 skullSource = headSource(point, uHead.w, uHead.xy, uHead.z, uHeadExtra.x);
  vec2 hairSource = headSource(point, uHead.w + uHairYaw, uHead.xy + vec2(uHeadExtra.w, 0.), uHead.z, uHeadExtra.x);
  vec2 headSample = mix(skullSource, hairSource, hair);
  vec2 source = mix(point, headSample, head) - torso * uHeadExtra.yz;
  vec2 uv = clamp(source / uSize, vec2(0.), vec2(1.));
  vec3 color = texture2D(uPortrait, uv).rgb;
  color = patch(uMouth, uMouthRect, skullSource, color);
  color = patch(uEyes, uEyeRect, skullSource, color);
  // Turning changes how the key light falls across the face: brighten the near side a touch.
  float sideNow = clamp((point.x - uFace.x) / uFace.y, -1., 1.);
  float shade = 1. + uHead.w * .32 * sideNow * head * smoothstep(1.3, .4, abs(sideNow));
  gl_FragColor = vec4(color * shade, 1.);
}`;

function compile(gl: WebGLRenderingContext, kind: number, source: string) {
  const shader = gl.createShader(kind);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

function texture(gl: WebGLRenderingContext, unit: number) {
  const handle = gl.createTexture();
  gl.activeTexture(gl.TEXTURE0 + unit);
  gl.bindTexture(gl.TEXTURE_2D, handle);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  return handle;
}

function rectOf(canvas: HTMLCanvasElement) {
  const percent = (value: string, total: number) => parseFloat(value) / 100 * total;
  return [
    percent(canvas.style.left, portraitSize[0]), percent(canvas.style.top, portraitSize[1]),
    percent(canvas.style.width, portraitSize[0]), percent(canvas.style.height, portraitSize[1]),
  ] as const;
}

export async function makeInterviewerWarp(
  canvas: HTMLCanvasElement, mouth: HTMLCanvasElement, eyes: HTMLCanvasElement,
): Promise<InterviewerWarp | null> {
  const context = canvas.getContext("webgl", { alpha: false, antialias: false, premultipliedAlpha: false, preserveDrawingBuffer: false });
  if (!context) return null;
  const gl: WebGLRenderingContext = context;
  const portrait = new Image();
  const weights = new Image();
  portrait.src = interviewerPortrait;
  weights.src = weightsSource;
  try {
    await Promise.all([portrait.decode(), weights.decode()]);
  } catch {
    return null;
  }
  const vertex = compile(gl, gl.VERTEX_SHADER, vertexSource);
  const fragment = compile(gl, gl.FRAGMENT_SHADER, fragmentSource);
  const program = gl.createProgram();
  if (!vertex || !fragment || !program) return null;
  gl.attachShader(program, vertex);
  gl.attachShader(program, fragment);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program);

  const quad = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, quad);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const position = gl.getAttribLocation(program, "aPosition");
  gl.enableVertexAttribArray(position);
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);

  const uniform = (name: string) => gl.getUniformLocation(program, name);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
  texture(gl, 0);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, portrait);
  texture(gl, 1);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, weights);
  texture(gl, 2);
  texture(gl, 3);
  gl.uniform1i(uniform("uPortrait"), 0);
  gl.uniform1i(uniform("uWeights"), 1);
  gl.uniform1i(uniform("uMouth"), 2);
  gl.uniform1i(uniform("uEyes"), 3);
  gl.uniform2f(uniform("uSize"), portraitSize[0], portraitSize[1]);
  gl.uniform2f(uniform("uPivot"), pivot[0], pivot[1]);
  gl.uniform2f(uniform("uFace"), faceAxisX, faceHalfWidth);
  const headLocation = uniform("uHead");
  const extraLocation = uniform("uHeadExtra");
  const hairYawLocation = uniform("uHairYaw");
  const mouthRect = uniform("uMouthRect");
  const eyeRect = uniform("uEyeRect");
  let mouthSize = "";
  let eyeSize = "";

  function uploadPatch(unit: number, source: HTMLCanvasElement, previous: string, location: WebGLUniformLocation | null) {
    const key = `${source.width}x${source.height}:${source.style.left}:${source.style.top}`;
    gl.activeTexture(gl.TEXTURE0 + unit);
    if (!source.width || !source.height) return previous;
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
    if (key !== previous) gl.uniform4f(location, ...rectOf(source));
    return key;
  }

  function resize() {
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    const width = Math.max(1, Math.round(canvas.clientWidth * ratio));
    const height = Math.max(1, Math.round(canvas.clientHeight * ratio));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    gl.viewport(0, 0, width, height);
  }

  const radians = Math.PI / 180;
  function render(pose: HeadPose) {
    if (gl.isContextLost()) return false;
    resize();
    gl.uniform4f(headLocation, pose.dx, pose.dy, pose.roll * radians, pose.yaw * radians);
    gl.uniform4f(extraLocation, pose.pitch * pitchPixelsPerDegree, pose.torsoDx, pose.torsoDy, pose.hairDx);
    gl.uniform1f(hairYawLocation, pose.hairYaw * radians);
    mouthSize = uploadPatch(2, mouth, mouthSize, mouthRect);
    eyeSize = uploadPatch(3, eyes, eyeSize, eyeRect);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    return true;
  }

  function dispose() {
    gl.getExtension("WEBGL_lose_context")?.loseContext();
  }

  return { render, resize, dispose };
}
