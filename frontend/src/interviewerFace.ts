export type MouthWeights = readonly [closed: number, open: number, rounded: number, spread: number, soft: number];

export const closedMouth: MouthWeights = [1, 0, 0, 0, 0];
export const interviewerPortrait = new URL("./assets/job-interview/interviewer-rest.webp", import.meta.url).href;
const speechPoses = new URL("./assets/job-interview/interviewer-speech-poses.webp", import.meta.url).href;
const eyePoses = new URL("./assets/job-interview/interviewer-eye-expressions.webp", import.meta.url).href;

const portrait = { width: 1536, height: 1024 };
const crop = { x: 647, y: 408, width: 264, height: 240 };
const eyeCrop = { x: 629, y: 223, width: 299, height: 119 };
// Lip edges and chin positions measured in the aligned reference frames.
const landmarks = [
  { center: 132.6, width: 118.6, top: 68.4, bottom: 69, chin: 163.2 },
  { center: 132.6, width: 123.9, top: 63.5, bottom: 99, chin: 188.8 },
  { center: 131.8, width: 92.1, top: 74.4, bottom: 88.5, chin: 187.2 },
  { center: 131.9, width: 134.7, top: 62.9, bottom: 83.8, chin: 176.2 },
  { center: 131.4, width: 125.3, top: 70.1, bottom: 77.5, chin: 181 },
] as const;

function clamp(value: number, maximum: number) {
  return Math.max(0, Math.min(maximum, value));
}

function placeCanvas(canvas: HTMLCanvasElement, area: typeof crop) {
  canvas.width = area.width;
  canvas.height = area.height;
  canvas.style.left = `${area.x / portrait.width * 100}%`;
  canvas.style.top = `${area.y / portrait.height * 100}%`;
  canvas.style.width = `${area.width / portrait.width * 100}%`;
  canvas.style.height = `${area.height / portrait.height * 100}%`;
}

export function blinkAt(seconds: number) {
  const progress = seconds < .09 ? seconds / .09 : (.22 - seconds) / .13;
  const amount = clamp(progress, 1);
  return amount * amount * (3 - 2 * amount);
}

export async function makeInterviewerEyes(canvas: HTMLCanvasElement) {
  const painter = canvas.getContext("2d");
  if (!painter) return;
  const { width, height } = eyeCrop;
  placeCanvas(canvas, eyeCrop);
  const atlas = new Image();
  atlas.src = eyePoses;
  await atlas.decode();
  let visible = false;
  return (brow: number, blink: number) => {
    if (!visible && !brow && !blink) return;
    painter.clearRect(0, 0, width, height);
    visible = Boolean(brow || blink);
    if (brow) {
      painter.globalAlpha = brow * .85;
      painter.drawImage(atlas, 0, 0, width, height, 0, 0, width, height);
    }
    if (blink) {
      painter.globalAlpha = Math.min(1, blink * 2);
      painter.drawImage(atlas, width, 0, width, height, 0, 0, width, height);
      if (blink > .5) {
        painter.globalAlpha = (blink - .5) * 2;
        painter.drawImage(atlas, width * 2, 0, width, height, 0, 0, width, height);
      }
    }
  };
}

export async function makeInterviewerMouth(canvas: HTMLCanvasElement) {
  const output = canvas.getContext("2d");
  const scratch = document.createElement("canvas");
  const reader = scratch.getContext("2d", { willReadFrequently: true });
  if (!output || !reader) return;

  const { width, height } = crop;
  const stride = width * 4;
  placeCanvas(canvas, crop);
  scratch.width = width;
  scratch.height = height;

  const atlas = new Image();
  atlas.src = speechPoses;
  await atlas.decode();
  const poses = landmarks.map((pose, index) => {
    reader.drawImage(atlas, index * width, 0, width, height, 0, 0, width, height);
    return { ...pose, pixels: reader.getImageData(0, 0, width, height).data };
  });
  const patch = output.createImageData(width, height);
  const mask = new Float32Array(width * height);
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const distance = Math.hypot((x - 132) / 126, (y - 76) / (y < 76 ? 73 : 163));
      const t = clamp((1 - distance) / .29, 1);
      const index = y * width + x;
      mask[index] = t * t * (3 - 2 * t);
      patch.data[index * 4 + 3] = Math.round(mask[index] * 255);
    }
  }

  let visible = false;
  return (weights: MouthWeights) => {
    if (weights[0] > .992) {
      if (visible) output.clearRect(0, 0, width, height);
      visible = false;
      return;
    }
    visible = true;
    const shape = { center: 0, width: 0, top: 0, bottom: 0, chin: 0 };
    const contributors = poses.flatMap((pose, index) => {
      const weight = weights[index];
      shape.center += pose.center * weight;
      shape.width += pose.width * weight;
      shape.top += pose.top * weight;
      shape.bottom += pose.bottom * weight;
      shape.chin += pose.chin * weight;
      return weight > 0 ? [{ pose, weight }] : [];
    });
    const active = contributors.map(({ pose, weight }) => {
      const horizontalShift = pose.center - shape.center;
      const horizontalStretch = pose.width / shape.width - 1;
      const verticalOffsets = Array.from({ length: height }, (_, y) => {
        if (y < shape.top) return y * (pose.top / shape.top - 1);
        if (y < shape.bottom) {
          return pose.top + (y - shape.top) * (pose.bottom - pose.top) / (shape.bottom - shape.top) - y;
        }
        if (y < shape.chin) {
          return pose.bottom + (y - shape.bottom) * (pose.chin - pose.bottom) / (shape.chin - shape.bottom) - y;
        }
        return (pose.chin - shape.chin) * (height - y) / (height - shape.chin);
      });
      return { weight, pixels: pose.pixels, horizontalShift, horizontalStretch, verticalOffsets };
    });

    // Align the lip edges before blending the textures. All poses contribute to one deforming face.
    for (let y = 0; y < height; y += 1) {
      const lipDistance = Math.abs(y - (shape.top + shape.bottom) / 2);
      const horizontalInfluence = clamp(1 - lipDistance / 91, 1);
      for (let x = 0; x < width; x += 1) {
        const index = y * width + x;
        const t = mask[index];
        if (!t) continue;
        let red = 0;
        let green = 0;
        let blue = 0;
        for (const pose of active) {
          const sx = clamp(x + t * horizontalInfluence *
            (pose.horizontalShift + (x - shape.center) * pose.horizontalStretch), width - 1);
          const sy = clamp(y + t * pose.verticalOffsets[y], height - 1);
          const x0 = Math.min(Math.floor(sx), width - 2);
          const y0 = Math.min(Math.floor(sy), height - 2);
          const offset = y0 * stride + x0 * 4;
          const right = sx - x0;
          const bottom = sy - y0;
          const a = (1 - right) * (1 - bottom) * pose.weight;
          const b = right * (1 - bottom) * pose.weight;
          const c = (1 - right) * bottom * pose.weight;
          const d = right * bottom * pose.weight;
          const pixels = pose.pixels;
          red += pixels[offset] * a + pixels[offset + 4] * b + pixels[offset + stride] * c + pixels[offset + stride + 4] * d;
          green += pixels[offset + 1] * a + pixels[offset + 5] * b + pixels[offset + stride + 1] * c + pixels[offset + stride + 5] * d;
          blue += pixels[offset + 2] * a + pixels[offset + 6] * b + pixels[offset + stride + 2] * c + pixels[offset + stride + 6] * d;
        }
        const offset = index * 4;
        patch.data[offset] = red;
        patch.data[offset + 1] = green;
        patch.data[offset + 2] = blue;
      }
    }
    output.putImageData(patch, 0, 0);
  };
}
