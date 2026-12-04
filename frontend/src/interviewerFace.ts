export type MouthWeights = readonly [closed: number, open: number, rounded: number, spread: number, soft: number];

export const closedMouth: MouthWeights = [1, 0, 0, 0, 0];
export const interviewerPortrait = new URL("./assets/job-interview/interviewer-rest.webp", import.meta.url).href;
const speechPoses = new URL("./assets/job-interview/interviewer-speech-poses.webp", import.meta.url).href;
const eyePoses = new URL("./assets/job-interview/interviewer-eye-expressions.webp", import.meta.url).href;

const portrait = { width: 1536, height: 1024 };
const crop = { x: 604, y: 392, width: 352, height: 294 };
const atlasCrop = { x: 647, y: 408, width: 264, height: 240 };
const eyeAtlas = { x: 629, y: 223, width: 299, height: 119 };
const eyePadding = 8;
const eyeCrop = { x: eyeAtlas.x - eyePadding, y: eyeAtlas.y - eyePadding,
  width: eyeAtlas.width + 2 * eyePadding, height: eyeAtlas.height + 2 * eyePadding };
const atlasLeft = atlasCrop.x - crop.x;
const atlasTop = atlasCrop.y - crop.y;
const noseAnchor = 46;
const edgeFeather = 8;
// Atlas coordinates measured from the mouth opening, outer lower lip and chin silhouette.
const landmarks = [
  { center: 132, width: 123, top: 67, bottom: 70, lowerLip: 91, chin: 163 },
  { center: 131, width: 123, top: 65, bottom: 97, lowerLip: 120, chin: 188 },
  { center: 132, width: 96, top: 73, bottom: 91, lowerLip: 115, chin: 185 },
  { center: 131, width: 134, top: 66, bottom: 85, lowerLip: 109, chin: 175 },
  { center: 131, width: 125, top: 69, bottom: 79, lowerLip: 101, chin: 176 },
] as const;

function clamp(value: number, maximum: number) {
  return Math.max(0, Math.min(maximum, value));
}

function smoothUnit(value: number) {
  const t = clamp(value, 1);
  return t * t * (3 - 2 * t);
}

function expandPose(rest: Uint8ClampedArray, tile: Uint8ClampedArray, chinDrop: number) {
  const { width, height } = crop;
  const stride = width * 4;
  const pixels = new Uint8ClampedArray(rest.length);
  for (let y = 0; y < height; y += 1) {
    const tileY = y - atlasTop;
    // Carry the atlas jaw movement into the surrounding portrait before feathering the old tile edge.
    const paddingPull = chinDrop * .68 * smoothUnit((y - noseAnchor) / 64) * smoothUnit((height - 12 - y) / 82);
    const sy = Math.max(0, y - paddingPull);
    const y0 = Math.min(Math.floor(sy), height - 2);
    const fraction = sy - y0;
    for (let x = 0; x < width; x += 1) {
      const tileX = x - atlasLeft;
      const side = Math.min(tileX, atlasCrop.width - 1 - tileX);
      const vertical = Math.min(tileY, atlasCrop.height - 1 - tileY);
      const alpha = smoothUnit((side - 16) / 39) * smoothUnit(vertical / 18);
      const target = y * stride + x * 4;
      const source = y0 * stride + x * 4;
      if (alpha === 1) {
        pixels[target] = tile[target];
        pixels[target + 1] = tile[target + 1];
        pixels[target + 2] = tile[target + 2];
        continue;
      }
      for (let channel = 0; channel < 3; channel += 1) {
        const index = source + channel;
        const padding = rest[index] + (rest[index + stride] - rest[index]) * fraction;
        pixels[target + channel] = padding + (tile[target + channel] - padding) * alpha;
      }
    }
  }
  return pixels;
}

function placeCanvas(canvas: HTMLCanvasElement, area: typeof crop) {
  canvas.width = area.width;
  canvas.height = area.height;
  canvas.style.left = `${area.x / portrait.width * 100}%`;
  canvas.style.top = `${area.y / portrait.height * 100}%`;
  canvas.style.width = `${area.width / portrait.width * 100}%`;
  canvas.style.height = `${area.height / portrait.height * 100}%`;
}

export function blinkAt(age: number, duration: number) {
  if (age <= 0 || age >= duration) return 0;
  const peak = duration * .40;
  return smoothUnit(age < peak ? age / peak : (duration - age) / (duration - peak));
}

function eyeStamp(image: CanvasImageSource, x: number, y: number, width: number, height: number) {
  const stamp = document.createElement("canvas");
  stamp.width = width;
  stamp.height = height;
  const context = stamp.getContext("2d");
  if (!context) return stamp;
  context.drawImage(image, x, y, width, height, 0, 0, width, height);
  context.globalCompositeOperation = "destination-in";
  context.scale(width, height);
  const feather = context.createRadialGradient(.5, .5, .22, .5, .5, .5);
  feather.addColorStop(0, "#fff");
  feather.addColorStop(1, "#fff0");
  context.fillStyle = feather;
  context.fillRect(0, 0, 1, 1);
  return stamp;
}

export async function makeInterviewerEyes(canvas: HTMLCanvasElement) {
  const painter = canvas.getContext("2d");
  if (!painter) return;
  const { width, height } = eyeCrop;
  placeCanvas(canvas, eyeCrop);
  const atlas = new Image();
  const rest = new Image();
  atlas.src = eyePoses;
  rest.src = interviewerPortrait;
  await Promise.all([atlas.decode(), rest.decode()]);
  const neutral = document.createElement("canvas");
  neutral.width = width;
  neutral.height = height;
  neutral.getContext("2d")?.drawImage(rest, eyeCrop.x, eyeCrop.y, width, height, 0, 0, width, height);
  // Keep the source pixels at portrait scale and give the translated patches a transparent margin.
  const poses = [0, 1, 2].map((index) => {
    const pose = document.createElement("canvas");
    pose.width = width;
    pose.height = height;
    pose.getContext("2d")?.drawImage(atlas, index * eyeAtlas.width, 0, eyeAtlas.width, eyeAtlas.height,
      eyePadding, eyePadding, eyeAtlas.width, eyeAtlas.height);
    return pose;
  });
  function stamps(image: CanvasImageSource, positions: { x: number; y: number }[], w: number, h: number) {
    return positions.map(({ x, y }) => {
      x += eyePadding;
      y += eyePadding;
      return { x, y, image: eyeStamp(image, x, y, w, h) };
    });
  }
  const irises = stamps(neutral, [{ x: 54, y: 68 }, { x: 189, y: 64 }], 38, 32);
  const innerBrows = stamps(poses[0], [{ x: 81, y: 17 }, { x: 163, y: 17 }], 42, 39);
  const fullBrows = stamps(neutral, [{ x: 27, y: 15 }, { x: 166, y: 12 }], 106, 46);
  let visible = false;
  return (browLift: number, blink: number, gazeX = 0, gazeY = 0, thoughtBrow = 0) => {
    const gazing = Math.abs(gazeX) + Math.abs(gazeY) > .02;
    const show = Boolean(browLift || blink || gazing || thoughtBrow);
    if (!visible && !show) return;
    painter.clearRect(0, 0, width, height);
    visible = show;
    if (browLift) {
      painter.globalAlpha = clamp(browLift, 1);
      for (const brow of fullBrows) painter.drawImage(brow.image, brow.x, brow.y - browLift);
    }
    if (thoughtBrow) {
      painter.globalAlpha = thoughtBrow;
      for (const inner of innerBrows) painter.drawImage(inner.image, inner.x, inner.y - 3 * thoughtBrow);
    }
    if (gazing && blink < 1) {
      painter.globalAlpha = 1 - blink;
      for (const iris of irises) painter.drawImage(iris.image, iris.x + gazeX, iris.y + gazeY);
    }
    if (blink) {
      painter.globalAlpha = Math.min(1, blink * 2);
      painter.drawImage(poses[1], 0, 0);
      if (blink > .5) {
        painter.globalAlpha = (blink - .5) * 2;
        painter.drawImage(poses[2], 0, 0);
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
  const rest = new Image();
  atlas.src = speechPoses;
  rest.src = interviewerPortrait;
  await Promise.all([atlas.decode(), rest.decode()]);
  reader.drawImage(rest, crop.x, crop.y, width, height, 0, 0, width, height);
  const restPixels = reader.getImageData(0, 0, width, height).data;
  const poses = landmarks.map((pose, index) => {
    reader.drawImage(atlas, index * atlasCrop.width, 0, atlasCrop.width, atlasCrop.height,
      atlasLeft, atlasTop, atlasCrop.width, atlasCrop.height);
    const tile = reader.getImageData(0, 0, width, height).data;
    return {
      center: pose.center + atlasLeft, width: pose.width, top: pose.top + atlasTop, bottom: pose.bottom + atlasTop,
      lowerLip: pose.lowerLip + atlasTop, chin: pose.chin + atlasTop,
      pixels: index === 0 ? restPixels : expandPose(restPixels, tile, pose.chin - landmarks[0].chin),
      verticalOffsets: new Float64Array(height),
    };
  });
  const patch = output.createImageData(width, height);
  const mask = new Float32Array(width * height);
  const rowStart = new Uint16Array(height).fill(width);
  const rowEnd = new Uint16Array(height);
  const cheekX = new Float64Array(width);
  const smileX = new Float64Array(width);
  const contourMix = Float64Array.from({ length: width }, (_, x) =>
    smoothUnit((Math.abs(x - poses[0].center) - 87) / 24));
  const contourY = Float64Array.from({ length: height }, (_, y) =>
    .48 * smoothUnit((y - noseAnchor) / 64) * smoothUnit((height - 12 - y) / 82));
  const radialCenterY = height * .45;
  for (let y = noseAnchor + 1; y < height; y += 1) {
    const noseFade = smoothUnit((y - noseAnchor) / 24);
    for (let x = 0; x < width; x += 1) {
      const distance = Math.hypot((x - poses[0].center) / (width * .53), (y - radialCenterY) / (height * .55));
      const edge = Math.min(x, width - 1 - x, y, height - 1 - y);
      const alpha = smoothUnit((1 - distance) / .25) * clamp(edge / edgeFeather, 1) * noseFade;
      const opacity = Math.round(alpha * 255);
      if (!opacity) continue;
      const index = y * width + x;
      mask[index] = alpha;
      patch.data[index * 4 + 3] = opacity;
      rowStart[y] = Math.min(rowStart[y], x);
      rowEnd[y] = x + 1;
    }
  }

  let visible = false;
  let previousCorner = 0;
  let previouslyClosed = true;
  return (weights: MouthWeights, mouthCorner = 0) => {
    const closed = weights[0] > .992;
    if (closed && Math.abs(mouthCorner) < .001) {
      if (visible) output.clearRect(0, 0, width, height);
      visible = false;
      return;
    }
    if (visible && closed && previouslyClosed && Math.abs(mouthCorner - previousCorner) < .001) return;
    visible = true;
    if (closed) weights = closedMouth;
    previouslyClosed = closed;
    previousCorner = mouthCorner;
    const shape = { center: 0, width: 0, top: 0, bottom: 0, lowerLip: 0, chin: 0 };
    const contributors = poses.flatMap((pose, index) => {
      const weight = weights[index];
      shape.center += pose.center * weight;
      shape.width += pose.width * weight;
      shape.top += pose.top * weight;
      shape.bottom += pose.bottom * weight;
      shape.lowerLip += pose.lowerLip * weight;
      shape.chin += pose.chin * weight;
      return weight > 0 ? [{ pose, weight }] : [];
    });
    const active = contributors.map(({ pose, weight }) => {
      const horizontalShift = pose.center - shape.center;
      const horizontalStretch = pose.width / shape.width - 1;
      const { verticalOffsets } = pose;
      function verticalOffset(y: number) {
        if (y < shape.top) return clamp((y - noseAnchor) / (shape.top - noseAnchor), 1) * (pose.top - shape.top);
        if (y < shape.bottom) {
          return pose.top + (y - shape.top) * (pose.bottom - pose.top) / (shape.bottom - shape.top) - y;
        }
        if (y < shape.chin) {
          return pose.bottom + (y - shape.bottom) * (pose.chin - pose.bottom) / (shape.chin - shape.bottom) - y;
        }
        return (pose.chin - shape.chin) * (height - y) / (height - shape.chin);
      }
      for (let y = 0; y < height; y += 1) verticalOffsets[y] = verticalOffset(y);
      return { weight, pixels: pose.pixels, horizontalShift, horizontalStretch, verticalOffsets };
    });

    const lipCenter = (shape.top + shape.bottom) / 2;
    const aperture = clamp((shape.bottom - shape.top - 3) / 29, 1);
    const jawReach = Math.max(1, shape.chin - shape.lowerLip - 14);
    for (let x = 0; x < width; x += 1) {
      const fromMidline = x - shape.center;
      const fromCorner = Math.abs(fromMidline) - shape.width / 2;
      cheekX[x] = Math.sign(fromMidline) * 1.5 * aperture * smoothUnit(1 - Math.abs(fromCorner) / 30);
      if (mouthCorner) smileX[x] = smoothUnit(1 - Math.abs(fromCorner) / 26);
    }
    // Align each texture against the same lip shape before applying the shared cheek and chin pull.
    for (let y = noseAnchor + 1; y < height; y += 1) {
      const lipDistance = Math.abs(y - lipCenter);
      const horizontalInfluence = clamp(1 - lipDistance / 91, 1);
      const cheekY = smoothUnit(1 - Math.abs(y - lipCenter - 12) / 44);
      const chinPull = 3.6 * aperture * smoothUnit(Math.min((y - shape.lowerLip) / 14, (shape.chin - y) / jawReach));
      const contourPull = (shape.chin - poses[0].chin) * contourY[y];
      const cornerLift = 14 * mouthCorner * smoothUnit(1 - lipDistance / 30);
      for (let x = rowStart[y]; x < rowEnd[y]; x += 1) {
        const index = y * width + x;
        const t = mask[index];
        const cheekPull = cheekX[x] * cheekY;
        const sourceX = x - t * cheekPull;
        const corner = cornerLift * smileX[x];
        const sourceY = y - t * (chinPull + Math.abs(cheekPull) * .7 - corner);
        let red = 0;
        let green = 0;
        let blue = 0;
        const contour = contourMix[x];
        // At the skin/hair boundary use one warped contour so blending poses cannot draw two edges.
        if (contour) {
          const sy = clamp(sourceY - t * contourPull, height - 1);
          const y0 = Math.min(Math.floor(sy), height - 2);
          const offset = y0 * stride + x * 4;
          const a = (1 - (sy - y0)) * contour;
          const b = contour - a;
          red = restPixels[offset] * a + restPixels[offset + stride] * b;
          green = restPixels[offset + 1] * a + restPixels[offset + stride + 1] * b;
          blue = restPixels[offset + 2] * a + restPixels[offset + stride + 2] * b;
        }
        const interior = 1 - contour;
        for (let i = 0; interior && i < active.length; i += 1) {
          const pose = active[i];
          const sx = clamp(sourceX + t * horizontalInfluence *
            (pose.horizontalShift + (x - shape.center) * pose.horizontalStretch), width - 1);
          const sy = clamp(sourceY + t * pose.verticalOffsets[y], height - 1);
          const x0 = Math.min(Math.floor(sx), width - 2);
          const y0 = Math.min(Math.floor(sy), height - 2);
          const offset = y0 * stride + x0 * 4;
          const right = sx - x0;
          const bottom = sy - y0;
          const weight = pose.weight * interior;
          const a = (1 - right) * (1 - bottom) * weight;
          const b = right * (1 - bottom) * weight;
          const c = (1 - right) * bottom * weight;
          const d = right * bottom * weight;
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
