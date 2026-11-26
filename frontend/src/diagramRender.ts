import type { DiagramKind } from "./diagrams";

export type RenderedDiagram = { svg: string; width: number; height: number };

const header: Record<DiagramKind, RegExp> = {
  dfd: /^flowchart[ \t]/, usecase: /^usecase-beta(?:\s|$)/, er: /^erDiagram(?:\s|$)/,
  architecture: /^flowchart[ \t]/, sequence: /^sequenceDiagram(?:\s|$)/, flowchart: /^flowchart[ \t]/,
};
let renderer: Promise<typeof import("mermaid").default> | undefined;

async function loadRenderer() {
  const { default: mermaid } = await import("mermaid");
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: "strict",
    htmlLabels: false,
    suppressErrorRendering: true,
    maxTextSize: 24_000,
    maxEdges: 100,
    theme: "default",
    fontFamily: "Arial, Microsoft YaHei, sans-serif",
  });
  return mermaid;
}

export async function renderDiagram(source: string, kind: DiagramKind): Promise<RenderedDiagram> {
  if (!header[kind].test(source) || source.length > 24_000) throw new Error("请使用当前图类型的 Mermaid 源码。");
  if (/%%\s*\{|^\s*---\s*$|^\s*(?:click|link|links)\s|\/\/|\b(?:data|javascript|img|image)\s*:/im.test(source)) {
    throw new Error("请移除源码中的外部资源、交互链接或渲染配置。");
  }
  renderer ??= loadRenderer().catch((error) => { renderer = undefined; throw error; });
  const mermaid = await renderer;
  await mermaid.parse(source);
  const { svg } = await mermaid.render("edu-diagram-" + crypto.randomUUID(), source);
  const image = new DOMParser().parseFromString(svg, "image/svg+xml").documentElement;
  const [, , width, height] = (image.getAttribute("viewBox") ?? "").trim().split(/[\s,]+/).map(Number);
  if (image.localName !== "svg" || !(width > 0 && height > 0) || !Number.isFinite(width + height)) {
    throw new Error("渲染结果缺少有效的图形尺寸。");
  }
  image.setAttribute("width", String(Math.ceil(width)));
  image.setAttribute("height", String(Math.ceil(height)));
  image.removeAttribute("style");
  return { svg: new XMLSerializer().serializeToString(image), width: Math.ceil(width), height: Math.ceil(height) };
}

export function diagramBlob(svg: string) {
  return new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
}

export async function diagramPng(diagram: RenderedDiagram): Promise<Blob> {
  const url = URL.createObjectURL(diagramBlob(diagram.svg));
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const scale = Math.min(2, 4096 / Math.max(diagram.width, diagram.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(diagram.width * scale));
    canvas.height = Math.max(1, Math.round(diagram.height * scale));
    const context = canvas.getContext("2d");
    if (!context) throw new Error("无法创建 PNG。");
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    return await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob((blob) => blob ? resolve(blob) : reject(new Error("无法导出 PNG。")), "image/png");
    });
  } finally {
    URL.revokeObjectURL(url);
  }
}

export function downloadDiagram(blob: Blob, title: string, extension: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = (title.trim().replace(/[\\/:*?"<>|]/g, "-") || "计算机绘图") + "." + extension;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
