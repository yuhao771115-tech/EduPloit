export type MouthWeights = readonly [
  closed: number, open: number, rounded: number, spread: number, softOpen: number, labiodental: number,
];

export const closedMouth: MouthWeights = [1, 0, 0, 0, 0, 0];

const portrait = { width: 1536, height: 1024 };
const crop = { x: 665, y: 426, width: 226, height: 186 };
const frames = [
  { url: new URL("./assets/job-interview/interviewer-rest.webp", import.meta.url).href, x: 113, y: 51, rx: 58, ry: 19, chinY: 150 },
  { url: new URL("./assets/job-interview/interviewer-speaking.webp", import.meta.url).href, x: 114, y: 61, rx: 56, ry: 31, chinY: 158 },
  { url: new URL("./assets/job-interview/interviewer-rounded.webp", import.meta.url).href, x: 113, y: 55, rx: 44, ry: 23, chinY: 153 },
  { url: new URL("./assets/job-interview/interviewer-spread.webp", import.meta.url).href, x: 113, y: 53, rx: 59, ry: 22, chinY: 151 },
  { url: new URL("./assets/job-interview/interviewer-soft-open.webp", import.meta.url).href, x: 113, y: 55, rx: 57, ry: 23, chinY: 152 },
  { url: new URL("./assets/job-interview/interviewer-labiodental.webp", import.meta.url).href, x: 113, y: 52, rx: 57, ry: 21, chinY: 150 },
] as const;

export const interviewerPortrait = frames[0].url;

function clamp(value: number, maximum = 1) {
  return Math.max(0, Math.min(maximum, value));
}

export async function makeInterviewerMouth(canvas: HTMLCanvasElement) {
  const output = canvas.getContext("2d");
  const scratch = document.createElement("canvas");
  const reader = scratch.getContext("2d", { willReadFrequently: true });
  if (!output || !reader) return;
  canvas.width = scratch.width = crop.width;
  canvas.height = scratch.height = crop.height;
  const { width, height } = crop;
  canvas.style.left = `${crop.x / portrait.width * 100}%`;
  canvas.style.top = `${crop.y / portrait.height * 100}%`;
  canvas.style.width = `${width / portrait.width * 100}%`;
  canvas.style.height = `${height / portrait.height * 100}%`;
  const stride = width * 4;
  const poses = await Promise.all(frames.map(async (frame) => {
    const image = new Image();
    image.src = frame.url;
    await image.decode();
    reader.drawImage(image, crop.x, crop.y, width, height, 0, 0, width, height);
    return { ...frame, pixels: reader.getImageData(0, 0, width, height).data };
  }));
  const patch = output.createImageData(width, height);
  const coverage = new Float32Array(width * height);
  const lipCoverage = new Float32Array(width * height);
  for (let y = 0; y < height; y += 1) {
    const lip = clamp((133 - y) / 50);
    const lipInfluence = lip * lip * (3 - 2 * lip);
    for (let x = 0; x < width; x += 1) {
      const verticalRadius = y < 60 ? 60 : 124;
      const distance = Math.hypot((x - 113) / 112, (y - 60) / verticalRadius);
      const edge = clamp((1 - distance) / .3);
      const strength = edge * edge * (3 - 2 * edge);
      const index = y * width + x;
      coverage[index] = strength;
      lipCoverage[index] = strength * lipInfluence;
      patch.data[index * 4 + 3] = Math.round(strength * 255);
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
    let centerX = 0;
    let centerY = 0;
    let radiusX = 0;
    let radiusY = 0;
    let chinY = 0;
    for (const [index, pose] of poses.entries()) {
      const weight = weights[index];
      centerX += pose.x * weight;
      centerY += pose.y * weight;
      radiusX += pose.rx * weight;
      radiusY += pose.ry * weight;
      chinY += pose.chinY * weight;
    }
    const active = poses.flatMap((pose, index) => weights[index] > 0 ? [{
      weight: weights[index],
      dx: pose.x - centerX,
      dy: pose.y - centerY,
      chinShift: pose.chinY - chinY,
      scaleX: pose.rx / radiusX - 1,
      scaleY: pose.ry / radiusY - 1,
      pixels: pose.pixels,
    }] : []);

    // The mouth contours stretch as they open, while the chin follows a smaller vertical movement.
    for (let y = 0; y < height; y += 1) {
      for (let x = 0; x < width; x += 1) {
        const index = y * width + x;
        const fade = coverage[index];
        if (!fade) continue;
        const lipFade = lipCoverage[index];
        const chinFade = fade - lipFade;
        let red = 0;
        let green = 0;
        let blue = 0;
        for (const pose of active) {
          const sx = clamp(x + lipFade * (pose.dx + (x - centerX) * pose.scaleX), width - 1);
          const sy = clamp(y + lipFade * (pose.dy + (y - centerY) * pose.scaleY) + chinFade * pose.chinShift, height - 1);
          const x0 = Math.min(Math.floor(sx), width - 2);
          const y0 = Math.min(Math.floor(sy), height - 2);
          const offset = y0 * stride + x0 * 4;
          const right = sx - x0;
          const bottom = sy - y0;
          const topLeft = (1 - right) * (1 - bottom) * pose.weight;
          const topRight = right * (1 - bottom) * pose.weight;
          const bottomLeft = (1 - right) * bottom * pose.weight;
          const bottomRight = right * bottom * pose.weight;
          const pixels = pose.pixels;
          red += pixels[offset] * topLeft + pixels[offset + 4] * topRight
            + pixels[offset + stride] * bottomLeft + pixels[offset + stride + 4] * bottomRight;
          green += pixels[offset + 1] * topLeft + pixels[offset + 5] * topRight
            + pixels[offset + stride + 1] * bottomLeft + pixels[offset + stride + 5] * bottomRight;
          blue += pixels[offset + 2] * topLeft + pixels[offset + 6] * topRight
            + pixels[offset + stride + 2] * bottomLeft + pixels[offset + stride + 6] * bottomRight;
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
