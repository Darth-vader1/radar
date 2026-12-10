// Crawl schedules are 5-field cron expressions evaluated in UTC by the backend scheduler.
// These helpers describe them in the viewer's local time.

export const PRESET_CRONS = ["", "0 */6 * * *", "0 */12 * * *", "0 5 * * *", "0 1 * * 0"];

/** Labels depend on the viewer's timezone, so build them in the browser (not at import time). */
export function schedulePresets(): { cron: string; label: string }[] {
  return PRESET_CRONS.map((cron) => ({ cron, label: describeSchedule(cron) }));
}

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

/** A UTC hour:minute shown as local clock time, e.g. "06:00". */
function localTime(minute: number, hour: number): string {
  const d = new Date();
  d.setUTCHours(hour, minute, 0, 0);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
}

function dailyLabel(minute: number, hour: number): string {
  return `Daily at ${localTime(minute, hour)}`;
}

function weeklyLabel(minute: number, hour: number, weekday: number): string {
  // Shift the weekday if converting to local time crosses midnight.
  const d = new Date();
  const diff = (weekday - d.getUTCDay() + 7) % 7;
  d.setUTCDate(d.getUTCDate() + diff);
  d.setUTCHours(hour, minute, 0, 0);
  return `Weekly, ${DAYS[d.getDay()]} ${localTime(minute, hour)}`;
}

/** Plain-language description of a cron expression; falls back to the raw expression. */
export function describeSchedule(cron: string | null | undefined): string {
  if (!cron) return "Off (manual only)";
  const parts = cron.trim().split(/\s+/);
  if (parts.length !== 5) return `Custom (${cron})`;
  const [m, h, dom, mon, dow] = parts;
  const isNum = (v: string) => /^\d+$/.test(v);
  const everyHours = /^\*\/(\d+)$/.exec(h);
  if (isNum(m) && everyHours && dom === "*" && mon === "*" && dow === "*") {
    const n = Number(everyHours[1]);
    return n === 1 ? "Every hour" : `Every ${n} hours`;
  }
  if (isNum(m) && isNum(h) && dom === "*" && mon === "*" && dow === "*") return dailyLabel(Number(m), Number(h));
  if (isNum(m) && isNum(h) && dom === "*" && mon === "*" && isNum(dow)) {
    return weeklyLabel(Number(m), Number(h), Number(dow) % 7);
  }
  return `Custom (${cron})`;
}

/** "in 3h 20m" / "in 12 min" / "now". */
export function timeUntil(iso: string): string {
  const mins = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
  if (mins <= 0) return "now";
  if (mins < 60) return `in ${mins} min`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `in ${h}h${mins % 60 ? ` ${mins % 60}m` : ""}`;
  const d = Math.round(h / 24);
  return `in ${d} day${d === 1 ? "" : "s"}`;
}

/** "2 min ago" / "3h ago" / "5 days ago". */
export function timeAgo(iso: string): string {
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.round(h / 24);
  return `${d} day${d === 1 ? "" : "s"} ago`;
}
