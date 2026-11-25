export type Section = { title: string; topics: string[] };
export type Outline = { title: string; subtitle: string; sections: Section[] };
export type Message = { role: "user" | "assistant"; content: string; version: number | null };
export type TextField = { key: string; label: string; value: string; max_length: number; optional: boolean };
export type TextDraft = { field: TextField; value: string };
export type Template = { slug: string; name: string; version: number; tagline: string };
export type TemplateOption = Template & {
  cover_asset: string;
  cover_layout: "split" | "image" | "stacked";
  cover_background: string;
  cover_foreground: string;
  cover_accent: string;
  heading_font: string;
};
export type ChartVisual = {
  data: { labels: string[]; values: number[]; unit: "" | "%" };
  kind: "column" | "line";
  minimum: number; maximum: number; major_unit: number; grid_color: string; text_color: string;
};
export type SlideElement = {
  x: number; y: number; width: number; height: number; color: string; lines: string[] | null;
  font_size: number; line_height: number; bold: boolean; editable: TextField | null;
  shape?: "rectangle" | "ellipse" | "arrow";
  radius?: number;
  stroke?: string | null;
  stroke_width?: number;
  filled?: boolean;
  font?: string;
  align?: "left" | "center" | "right";
  asset?: string | null;
  chart?: ChartVisual | null;
};
export type Slide = { title: string; background: string; elements: SlideElement[] };
export type Deck = { id: string; version: number; title: string; width: number; height: number; design_version?: number;
  template?: Template | null; slides: Slide[] };
export type Version = { id: string; version: number; origin: "generated" | "manual" | "ai"; created_at: string };
export type Conversation = { id: string; title: string; updated_at: string; latest_version: number | null };
export type Workspace = Conversation & {
  revision: number; outline: Outline | null; messages: Message[]; versions: Version[]; deck: Deck | null; draft_changed: boolean;
};
