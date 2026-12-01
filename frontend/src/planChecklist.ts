export const planPath = "/plans";
export const planApi = "/plan-checklist";

export type PlanTask = {
  id: string;
  due_on: string;
  title: string;
  notes: string;
  completed: boolean;
  reminder_read: boolean;
  assessed: boolean;
};

export function localDate() {
  const now = new Date();
  return [String(now.getFullYear()).padStart(4, "0"), String(now.getMonth() + 1).padStart(2, "0"),
    String(now.getDate()).padStart(2, "0")].join("-");
}

export function calendarDate(value: string) {
  return new Date(`${value}T00:00:00Z`);
}

export function dateKey(value: Date) {
  const year = value.getUTCFullYear();
  return year >= 1 && year <= 9999 ? value.toISOString().slice(0, 10) : null;
}

export function validDate(value: string | null): value is string {
  return value !== null && /^\d{4}-\d{2}-\d{2}$/.test(value)
    && Number.isFinite(calendarDate(value).getTime()) && dateKey(calendarDate(value)) === value;
}

const fullDate = new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "long", day: "numeric", weekday: "long", timeZone: "UTC" });
const shortDate = new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric", timeZone: "UTC" });

export function formatPlanDate(value: string, full = false) {
  return (full ? fullDate : shortDate).format(calendarDate(value));
}

export function planDatePath(date: string) {
  return `${planPath}?date=${date}`;
}

export function daysUntil(date: string, today: string) {
  return (calendarDate(date).getTime() - calendarDate(today).getTime()) / 86_400_000;
}

export function reminderLabel(date: string, today: string) {
  const days = daysUntil(date, today);
  return days === 0 ? "今天到期" : days === 1 ? "明天到期" : `${days} 天后到期`;
}
