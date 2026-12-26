// Shows changes right away, before the touch screen has heard about them.
//
// The phone keeps two things: the last copy it was sent, and a list of changes made since. What
// you see is the copy with those changes played on top. Once they're synced, a fresh copy comes
// back that already has them in it, so nothing here needs to be undone.

export const choreKey = (c) => `${c.chore_id}:${c.day}:${c.member_id || 0}`;

const everyDay = (days, change) => Object.fromEntries(Object.entries(days).map(([day, rows]) => [day, change(rows, day)]));

function changeChore(copy, op, change) {
  const key = choreKey(op);
  return { ...copy, chores: everyDay(copy.chores, (rows) => rows.map((c) => (c.key === key ? change(c) : c))) };
}

const without = (approvals, op) => approvals.filter((a) => a.key !== choreKey(op));
const changeMember = (copy, id, change) => ({ ...copy, members: copy.members.map((m) => (m.id === id ? change(m) : m)) });

function earn(copy, memberId, stars) {
  return changeMember(copy, memberId, (m) => (m.pet
    ? { ...m, pet: { ...m.pet, stars: Math.max(0, m.pet.stars + stars), to_spend: Math.max(0, m.pet.to_spend + stars) } }
    : m));
}

const findChore = (copy, op) => (copy.chores[op.day] || []).concat(...Object.values(copy.chores)).find((c) => c.key === choreKey(op));

const EVENT_KEYS = ['title', 'location', 'notes', 'all_day', 'start_date', 'start_time', 'end_date', 'end_time', 'member_ids'];
const pick = (op) => Object.fromEntries(EVENT_KEYS.filter((k) => k in op).map((k) => [k, op[k]]));

// Which of the times on the calendar a change is for: one, that one and later, or all of them.
const touches = (op) => (e) => e.id === op.event_id
  && (!op.occ || !op.scope || op.scope === 'all' || (op.scope === 'one' ? e.occ === op.occ : e.occ >= op.occ));

const PLAY = {
  'chore.done': (copy, op) => {
    const chore = findChore(copy, op);
    if (!chore || chore.status !== 'todo') return copy;
    const by = op.member_id || op.by;
    const next = earn(changeChore(copy, op, (c) => ({ ...c, status: 'done', done_by: by })), by, chore.stars);
    const me = copy.members.find((m) => m.id === op.by);
    if (!me?.parent) return next;
    return { ...next, approvals: [...next.approvals, { ...chore, done_by: by }] };
  },
  'chore.undo': (copy, op) => {
    const chore = findChore(copy, op);
    if (!chore || chore.status !== 'done') return copy;
    const next = earn(changeChore(copy, op, (c) => ({ ...c, status: 'todo', done_by: null })), chore.done_by, -chore.stars);
    return { ...next, approvals: without(next.approvals, op) };
  },
  'chore.approve': (copy, op) => {
    const waiting = copy.approvals.find((a) => a.key === choreKey(op));
    if (!waiting) return copy;
    const next = changeChore(copy, op, (c) => ({ ...c, status: 'approved' }));
    return {
      ...changeMember(next, waiting.done_by, (m) => ({ ...m, balance: m.balance + waiting.reward })),
      approvals: without(next.approvals, op),
    };
  },
  'chore.send_back': (copy, op) => PLAY['chore.undo']({ ...copy, approvals: without(copy.approvals, op) }, op),

  'routine.tick': (copy, op) => {
    let changed = false;
    const routines = {
      ...copy.routines,
      [op.day]: (copy.routines[op.day] || []).map((r) => (r.period !== op.period || r.member_id !== op.member_id ? r : {
        ...r,
        steps: r.steps.map((s) => {
          if (s.id !== op.step_id || s.done === op.done) return s;
          changed = true;
          return { ...s, done: op.done };
        }),
      })),
    };
    return changed ? earn({ ...copy, routines }, op.member_id, op.done ? 1 : -1) : copy;
  },

  'list.add': (copy, op) => ({
    ...copy,
    lists: copy.lists.map((l) => {
      if (l.id !== op.list_id) return l;
      const same = (i) => i.text.toLowerCase() === op.text.toLowerCase();
      const there = l.items.find(same);
      const items = there ? l.items.map((i) => (i === there ? { ...i, done: false } : i))
        : [{ id: `op:${op.id}`, text: op.text, done: false, section: '', pic: '', member_id: null }, ...l.items];
      return { ...l, items, quick: l.quick.filter((q) => q.toLowerCase() !== op.text.toLowerCase()) };
    }),
  }),
  'list.check': (copy, op) => ({
    ...copy,
    lists: copy.lists.map((l) => ({ ...l, items: l.items.map((i) => (i.id === op.item_id ? { ...i, done: op.done } : i)) })),
  }),
  'list.remove': (copy, op) => ({
    ...copy, lists: copy.lists.map((l) => ({ ...l, items: l.items.filter((i) => i.id !== op.item_id) })),
  }),

  'event.add': (copy, op) => ({
    ...copy,
    events: [...copy.events, {
      icon: '📅', picked_icon: '', location: '', notes: '', occ: null, owner: null, read_only: false, edited: null,
      ...pick(op), id: `op:${op.id}`, repeats: op.repeat && op.repeat !== 'none' ? 'Repeats' : '', unsynced: true,
    }],
  }),
  'event.edit': (copy, op) => {
    const mine = touches(op);
    const whole = op.occ && op.scope !== 'one'; // several times of a repeating event: each keeps its own day
    const { start_date: _s, end_date: _e, ...rest } = pick(op);
    return { ...copy, events: copy.events.map((e) => (mine(e) ? { ...e, ...(whole && e.occ !== op.occ ? rest : pick(op)), unsynced: true } : e)) };
  },
  'event.delete': (copy, op) => {
    const mine = touches(op);
    return { ...copy, events: copy.events.filter((e) => !mine(e)) };
  },

  'pet.pick': (copy, op) => changeMember(copy, op.by, (m) => {
    const kind = copy.pet_kinds.find((k) => k.kind === op.kind);
    return { ...m, pet: { ...m.pet, kind: op.kind, name: kind?.name || m.pet.name } };
  }),
  'pet.buy': (copy, op) => {
    const item = copy.shop?.items.find((i) => i.id === op.item);
    if (!item || item.own) return copy;
    const paid = changeMember(copy, op.by, (m) => ({ ...m, pet: { ...m.pet, to_spend: Math.max(0, m.pet.to_spend - item.price) } }));
    const owned = { ...paid, shop: { ...paid.shop, items: paid.shop.items.map((i) => (i.id === op.item ? { ...i, own: true } : i)) } };
    return PLAY['pet.use'](owned, { ...op, on: true });
  },
  'pet.use': (copy, op) => {
    const item = copy.shop?.items.find((i) => i.id === op.item);
    if (!item?.own) return copy;
    // Only one hat, one thing round the neck and one wallpaper at a time; any number of room things.
    const alone = item.kind !== 'room';
    const items = copy.shop.items.map((i) => (i.id === op.item ? { ...i, on: op.on } : alone && i.kind === item.kind ? { ...i, on: false } : i));
    const next = { ...copy, shop: { ...copy.shop, items } };
    if (item.kind !== 'hat' && item.kind !== 'neck') return next;
    return changeMember(next, op.by, (m) => ({ ...m, pet: { ...m.pet, [item.kind]: op.on ? item.pic : null } }));
  },
  'pet.gift': (copy) => (copy.shop ? { ...copy, shop: { ...copy.shop, gift: false } } : copy),
};

// Changes point at things this phone added as "op:<id>"; once the real id is known, use it.
export function withRealIds(op, refs) {
  const out = { ...op };
  for (const key of ['item_id', 'event_id']) {
    const real = typeof out[key] === 'string' && refs[out[key].slice(3)];
    if (real) out[key] = real;
  }
  return out;
}

export function apply(copy, queue, refs = {}) {
  return queue.reduce((now, op) => (PLAY[op.type] ? PLAY[op.type](now, withRealIds(op, refs)) : now), copy);
}
