import assert from 'node:assert/strict';
import { test } from 'node:test';

import { apply } from '../src/data/apply.js';
import { addDays, addMonths, ago, clock, dayTitle, monthWeeks, nowIn } from '../src/data/dates.js';
import { readAddress, readCode } from '../src/data/link.js';
import { birthdaysOn, choresOn, eventsOn } from '../src/data/look.js';

test('days and times', () => {
  assert.deepEqual(nowIn('America/New_York', new Date('2026-12-27T03:05:00Z')), { day: '2026-12-26', time: '22:05' });
  assert.equal(nowIn('America/New_York', new Date('2026-12-26T05:00:00Z')).time, '00:00');
  assert.equal(addDays('2026-12-31', 1), '2027-01-01');
  assert.equal(addMonths('2026-12-26', 1), '2027-01-01');
  assert.equal(addMonths('2026-01-26', -1), '2025-12-01');
  assert.equal(clock('00:05'), '12:05 AM');
  assert.equal(clock('15:00'), '3 PM');
  assert.equal(dayTitle('2026-12-27', '2026-12-26'), 'Tomorrow');
  assert.equal(dayTitle('2027-01-08', '2026-12-26'), 'Fri, Jan 8');
  assert.equal(ago(0, 2 * 86400000), '2 days ago');
});

test('a month starts on the right weekday and has all its days', () => {
  const weeks = monthWeeks('2026-02-10'); // February 2026 starts on a Sunday and is exactly 4 weeks
  assert.equal(weeks.length, 4);
  assert.equal(weeks[0][0], '2026-02-01');
  assert.equal(monthWeeks('2026-08-15').flat().filter((d) => d.startsWith('2026-08')).length, 31);
});

test('codes and addresses', () => {
  const code = readCode('familycalendar://connect?k=ab-c_1&u=http%3A%2F%2F192.168.1.20%3A8000&u=http%3A%2F%2Fpi.local%3A8000');
  assert.deepEqual(code, { secret: 'ab-c_1', urls: ['http://192.168.1.20:8000', 'http://pi.local:8000'] });
  assert.equal(readCode('https://example.com'), null);
  assert.equal(readCode('familycalendar://connect?k=abc'), null);
  assert.equal(readCode('familycalendar://connect?k=%E0%A4%A&u=x'), null);
  assert.equal(readAddress(' 192.168.1.20 '), 'http://192.168.1.20:8000');
  assert.equal(readAddress('http://pi.local:9000/'), 'http://pi.local:9000');
  assert.equal(readAddress('not an address'), null);
});

const DAY = '2026-12-26';
const copy = () => ({
  me: 2, today: DAY,
  members: [{ id: 1, name: 'Mom', parent: true, balance: 0 }, { id: 2, name: 'Sam', birthday: '02-29', balance: 0, pet: { stars: 9, to_spend: 5 } }],
  chores: { [DAY]: [{ key: `4:${DAY}:2`, chore_id: 4, day: DAY, member_id: 2, title: 'Dishes', reward: 50, stars: 2, status: 'todo', once: true }], '2026-12-27': [] },
  approvals: [], routines: { [DAY]: [{ period: 'morning', member_id: 2, steps: [{ id: 7, done: false }] }] },
  lists: [{ id: 1, items: [], quick: ['Milk'] }], pet_kinds: [],
  events: ['27', '28', '29'].map((d) => ({ id: 9, occ: `202612${d}`, title: 'Piano', all_day: false, start_date: `2026-12-${d}`, end_date: `2026-12-${d}`, start_time: '15:00', end_time: '16:00', member_ids: [2] })),
  shop: { gift: true, items: [{ id: 'cap', kind: 'hat', pic: '🧢', price: 5, own: false, on: false }, { id: 'crown', kind: 'hat', pic: '👑', price: 25, own: true, on: true }] },
});
const run = (...ops) => apply(copy(), ops.map((o, i) => ({ id: `id-${i}`, by: 2, ...o })));
const dishes = { chore_id: 4, day: DAY, member_id: 2 };

test('changes show right away', () => {
  let now = run({ type: 'chore.done', ...dishes }, { type: 'chore.done', ...dishes });
  assert.equal(now.chores[DAY][0].status, 'done');
  assert.equal(now.members[1].pet.stars, 11); // counted once
  now = run({ type: 'chore.done', ...dishes }, { type: 'chore.undo', ...dishes });
  assert.equal(now.members[1].pet.stars, 9);
  now = run({ type: 'routine.tick', day: DAY, period: 'morning', member_id: 2, step_id: 7, done: true });
  assert.equal(now.routines[DAY][0].steps[0].done, true);
  assert.equal(now.members[1].pet.stars, 10);
});

test('list items added offline can be checked off', () => {
  const now = run({ type: 'list.add', list_id: 1, text: 'milk' }, { type: 'list.check', item_id: 'op:id-0', done: true });
  assert.deepEqual(now.lists[0].items.map((i) => [i.text, i.done]), [['milk', true]]);
  assert.deepEqual(now.lists[0].quick, []);
});

test('changing one, later, or all times of a repeating event', () => {
  const edit = (scope) => run({ type: 'event.edit', event_id: 9, occ: '20261228', scope, title: 'Violin', start_date: '2026-12-28', end_date: '2026-12-28' })
    .events.map((e) => `${e.title} ${e.start_date.slice(8)}`);
  assert.deepEqual(edit('one'), ['Piano 27', 'Violin 28', 'Piano 29']);
  assert.deepEqual(edit('following'), ['Piano 27', 'Violin 28', 'Violin 29']);
  assert.deepEqual(edit('all'), ['Violin 27', 'Violin 28', 'Violin 29']);
  assert.equal(run({ type: 'event.delete', event_id: 9, occ: '20261228', scope: 'following' }).events.length, 1);
});

test('buying a hat pays for it and swaps the one that was on', () => {
  const now = run({ type: 'pet.buy', item: 'cap' });
  assert.equal(now.members[1].pet.to_spend, 0);
  assert.equal(now.members[1].pet.hat, '🧢');
  assert.deepEqual(now.shop.items.map((i) => i.on), [true, false]);
});

test('what is on a day', () => {
  const data = copy();
  assert.equal(eventsOn(data, '2026-12-27', 2).length, 1);
  assert.equal(eventsOn(data, '2026-12-27', 1).length, 0);
  data.events = [{ title: 'Late', all_day: false, start_date: '2026-12-27', end_date: '2026-12-28', start_time: '22:00', end_time: '00:00', member_ids: [], owner: null }];
  assert.equal(eventsOn(data, '2026-12-28').length, 0);
  assert.equal(choresOn(data, '2026-12-27', 2).length, 1); // a one-time chore stays until it's done
  assert.equal(birthdaysOn(data, '2027-02-28').length, 1);
  assert.equal(birthdaysOn(data, '2028-02-28').length, 0);
});
