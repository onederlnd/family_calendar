// Small questions the screens ask about the calendar's copy.

import { addDays, daysBetween, minutes } from './dates.js';

export const person = (data, id) => data.members.find((m) => m.id === id);
export const isEveryones = (e) => !e.member_ids.length && !e.owner;
export const isFor = (e, id) => (e.member_ids.length ? e.member_ids.includes(id) : e.owner === id);

// Same rule as the touch screen: your own events and the family's; parents, anyone's.
export const canChange = (data, e) => {
  const me = person(data, data.me);
  return !e.read_only && (me.parent || isFor(e, me.id) || isEveryones(e));
};

export function eventsOn(data, day, who = null) {
  return data.events
    .filter((e) => e.start_date <= day && day <= lastDay(e) && (who === null || isFor(e, who) || isEveryones(e)))
    .sort((a, b) => sortTime(a, day) - sortTime(b, day) || a.title.localeCompare(b.title));
}

// An event that ends at midnight isn't on the next day.
const lastDay = (e) => (!e.all_day && e.end_time === '00:00' && e.end_date > e.start_date ? addDays(e.end_date, -1) : e.end_date);
const sortTime = (e, day) => (e.all_day || e.start_date < day ? -1 : minutes(e.start_time));

export const birthdaysOn = (data, day) => data.members.filter((m) => m.birthday === day.slice(5)
  || (m.birthday === '02-29' && day.slice(5) === '02-28' && addDays(day, 1).slice(5) !== '02-29'));

// A day's chores for someone (null: open jobs). A one-time chore stays until it's done.
export function choresOn(data, day, memberId) {
  const mine = (c) => (c.member_id || null) === memberId;
  const today = (data.chores[day] || []).filter(mine);
  const keys = new Set(today.map((c) => c.key));
  const late = Object.entries(data.chores).filter(([d]) => d < day).flatMap(([, rows]) => rows)
    .filter((c) => mine(c) && c.once && c.status !== 'approved' && !keys.has(c.key));
  return [...late, ...today];
}

export const routinesOn = (data, day, memberId) => (data.routines[day] || []).filter((r) => r.member_id === memberId);

// The copy only looks two weeks ahead for chores and routines.
export const tooOld = (data, today) => daysBetween(data.today, today) >= Object.keys(data.chores).length;

export function money(cents) {
  const sign = cents < 0 ? '-' : '';
  return `${sign}$${(Math.abs(cents) / 100).toFixed(2)}`;
}

export const PET_PICTURES = { puppy: '🐶', kitten: '🐱', bunny: '🐰', fish: '🐠', dragon: '🐲' };
