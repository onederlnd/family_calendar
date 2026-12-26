// Days are plain "2026-12-26" text and times are "15:30", the same as the touch screen sends.
// Working on the text (in UTC inside these functions) keeps a phone in another time zone from
// putting things on the wrong day.

const DAY_NAMES = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
  'October', 'November', 'December'];

const pad = (n) => String(n).padStart(2, '0');
const parse = (day) => new Date(`${day}T00:00:00Z`);
const format = (d) => d.toISOString().slice(0, 10);

// Today's day and time in the family's own time zone: { day: "2026-12-26", time: "13:45" }.
export function nowIn(timezone, at = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: timezone, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    }).formatToParts(at);
    const get = (type) => parts.find((p) => p.type === type).value;
    return { day: `${get('year')}-${get('month')}-${get('day')}`, time: `${pad(Number(get('hour')) % 24)}:${get('minute')}` };
  } catch {
    // A phone that doesn't know the time zone: its own clock is the best guess.
    return {
      day: `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`,
      time: `${pad(at.getHours())}:${pad(at.getMinutes())}`,
    };
  }
}

export function addDays(day, n) {
  const d = parse(day);
  d.setUTCDate(d.getUTCDate() + n);
  return format(d);
}

export const daysBetween = (from, to) => Math.round((parse(to) - parse(from)) / 86400000);
export const weekday = (day) => parse(day).getUTCDay(); // Sunday is 0
export const dayNumber = (day) => Number(day.slice(8));
export const monthTitle = (day) => `${MONTHS[Number(day.slice(5, 7)) - 1]} ${day.slice(0, 4)}`;

// "Today", "Tomorrow", "Friday", "Fri, Jan 9"
export function dayTitle(day, today) {
  const away = daysBetween(today, day);
  if (away === 0) return 'Today';
  if (away === 1) return 'Tomorrow';
  if (away === -1) return 'Yesterday';
  if (away > 1 && away < 7) return DAY_NAMES[weekday(day)];
  return shortDate(day);
}

export const shortDate = (day) =>
  `${DAY_NAMES[weekday(day)].slice(0, 3)}, ${MONTHS[Number(day.slice(5, 7)) - 1].slice(0, 3)} ${dayNumber(day)}`;

// "15:30" is "3:30 PM"
export function clock(time) {
  const [h, m] = time.split(':').map(Number);
  return `${h % 12 || 12}${m ? `:${pad(m)}` : ''} ${h < 12 ? 'AM' : 'PM'}`;
}

export const minutes = (time) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3));
export const fromMinutes = (n) => `${pad(Math.floor(n / 60) % 24)}:${pad(n % 60)}`;

// The weeks of a month as rows of days, Sunday to Saturday, including the days around its edges.
export function monthWeeks(day) {
  const first = `${day.slice(0, 7)}-01`;
  const weeks = [];
  let d = addDays(first, -weekday(first));
  do {
    weeks.push(Array.from({ length: 7 }, (_, i) => addDays(d, i)));
    d = addDays(d, 7);
  } while (d.slice(0, 7) === first.slice(0, 7));
  return weeks;
}

export function addMonths(day, n) {
  const [y, m] = day.split('-').map(Number);
  const at = y * 12 + (m - 1) + n;
  return `${Math.floor(at / 12)}-${pad((at % 12) + 1)}-01`;
}

// "just now", "5 min ago", "3 hours ago", "2 days ago"
export function ago(then, now = Date.now()) {
  const s = Math.max(0, (now - then) / 1000);
  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'} ago`;
  if (s < 90) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return plural(Math.floor(s / 3600), 'hour');
  return plural(Math.floor(s / 86400), 'day');
}
