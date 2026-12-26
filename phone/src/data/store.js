// Everything the app remembers, and the syncing.
//
// - "saved" is kept on the phone: the last copy of the calendar, the changes waiting to be sent,
//   and where the touch screen lives. It's written after every change, so closing the app (or a
//   dead battery) loses nothing.
// - The token that proves this is your phone is kept apart, in the phone's secure storage.
//
// Storage, fetch and ids are passed in, so tests can run all of this without a phone.

import { call, findCalendar, Refused, Unreachable } from './api.js';
import { apply, withRealIds } from './apply.js';

const EMPTY = { calendar: null, urls: [], copy: null, queue: [], refs: {}, notes: [], syncedAt: null };
const AT_ONCE = 100; // changes sent in one go
const MAX_REFS = 300;
const MAX_NOTES = 20;
export const COPY_FORMAT = 1; // the touch screen's app/phone_snapshot.py FORMAT that this app reads

// Where to look next time: the address that just worked, then the ones the touch screen says it has
// (its address changes now and then, when the router restarts).
const addresses = (worked, told) => [...new Set([worked, ...told])];

export class Store {
  constructor({ storage, secure, fetch, uuid, now = () => new Date() }) {
    Object.assign(this, { storage, secure, fetch, uuid, now });
    this.saved = EMPTY;
    this.token = null;
    this.status = 'loading'; // loading | new | ready
    this.sync_ = 'idle'; // idle | syncing | away
    this.unknown = false; // the touch screen doesn't recognise this phone (an old backup was restored, say)
    this.erased = false; // it was disconnected
    this.outdated = false; // the touch screen sends a newer kind of copy than this app reads
    this.listeners = new Set();
    this.writing = Promise.resolve();
    this.running = null;
    this.view = null;
    this.snapshot = this.#picture();
  }

  // ---------- For the screens (React's useSyncExternalStore) ----------

  subscribe = (listener) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  getSnapshot = () => this.snapshot;

  #picture() {
    const { saved } = this;
    return {
      status: this.status, sync: this.sync_, unknown: this.unknown, erased: this.erased, outdated: this.outdated,
      data: this.view, waiting: saved.queue.length, notes: saved.notes, syncedAt: saved.syncedAt,
    };
  }

  #changed() {
    this.snapshot = this.#picture();
    this.listeners.forEach((l) => l());
  }

  #save(changes) {
    const redraw = 'copy' in changes || 'queue' in changes || 'refs' in changes;
    this.saved = { ...this.saved, ...changes };
    if (redraw) this.view = this.saved.copy && apply(this.saved.copy, this.saved.queue, this.saved.refs);
    const text = JSON.stringify(this.saved);
    this.writing = this.writing.catch(() => {}).then(() => this.storage.setItem('calendar', text));
    this.#changed();
    return this.writing;
  }

  async load() {
    try {
      const text = await this.storage.getItem('calendar');
      this.token = await this.secure.get();
      if (text) this.saved = { ...EMPTY, ...JSON.parse(text) };
    } catch {
      this.saved = EMPTY; // can't be read: connect again
    }
    const { copy, queue, refs } = this.saved;
    this.view = copy && apply(copy, queue, refs);
    this.status = this.token && copy ? 'ready' : 'new';
    this.#changed();
  }

  // ---------- Connecting ----------

  // Whose phone will it be? Returns { url, secret, member, need: "passcode" | "pin" | "new_pin" }.
  async checkCode({ urls, secret = '', number = '' }) {
    const url = await findCalendar(this.fetch, urls);
    return { url, ...(await call(this.fetch, url, 'code', { body: { secret, number } })) };
  }

  async connect({ url, secret }, pin, device) {
    const got = await call(this.fetch, url, 'connect', { body: { secret, pin, device } });
    // Connecting the same person to the same calendar again keeps the changes still waiting.
    const same = this.saved.calendar === got.calendar && this.saved.copy?.me === got.snapshot.me;
    await this.secure.set(got.token);
    this.token = got.token;
    this.unknown = this.erased = false;
    this.sync_ = 'idle';
    this.status = 'ready';
    await this.#save({
      ...EMPTY, ...(same && { queue: this.saved.queue, refs: this.saved.refs, notes: this.saved.notes }),
      calendar: got.calendar, urls: addresses(url, got.urls), copy: got.snapshot, syncedAt: Date.now(),
    });
    if (same && this.saved.queue.length) this.sync();
  }

  // ---------- Making changes ----------

  // Every change in the app goes through here: do("chore.done", { chore_id, day, member_id })
  do(type, fields = {}) {
    if (!this.saved.copy?.me) return;
    const op = { ...fields, id: this.uuid(), type, at: this.now().toISOString(), by: this.saved.copy.me };
    this.#save({ queue: [...this.saved.queue, op] });
    this.sync();
    return op.id;
  }

  clearNotes() {
    this.#save({ notes: [] });
  }

  // ---------- Syncing ----------

  // Safe to call any time. If one is already running, it goes round once more at the end, so a
  // change made in the middle isn't left behind.
  sync() {
    if (this.status !== 'ready' || this.unknown) return Promise.resolve(false);
    if (this.running) {
      this.again = true;
      return this.running;
    }
    this.running = this.#syncAll().finally(() => {
      this.running = null;
    });
    return this.running;
  }

  async #syncAll() {
    this.sync_ = 'syncing';
    this.#changed();
    try {
      const url = await findCalendar(this.fetch, this.saved.urls, this.saved.calendar);
      do {
        this.again = false;
        await this.#syncOnce(url);
      } while (this.again || this.saved.queue.length);
      this.sync_ = 'idle';
      return true;
    } catch (e) {
      await this.#problem(e);
      return false;
    } finally {
      this.#changed();
    }
  }

  async #syncOnce(url) {
    const sending = this.saved.queue.slice(0, AT_ONCE).map((op) => withRealIds(op, this.saved.refs));
    const got = await call(this.fetch, url, 'sync', {
      token: this.token,
      body: { now: this.now().toISOString(), stamp: this.saved.copy.stamp, ops: sending },
    });
    const answered = new Set(got.answers.map((a) => a.id));
    if (sending.length && !answered.size && got.snapshot?.me) throw new Unreachable(); // don't go round forever
    const refs = { ...this.saved.refs };
    got.answers.forEach((a) => { if (a.ref) refs[a.id] = a.ref; });
    const fresh = got.snapshot && this.#readable(got.snapshot) ? got.snapshot : this.saved.copy;
    this.outdated = Boolean(got.snapshot) && fresh !== got.snapshot;
    // Nobody is using this phone (that person was removed), so nobody's changes can be sent.
    const queue = fresh.me ? this.saved.queue.filter((op) => !answered.has(op.id)) : [];
    const notes = got.answers.filter((a) => a.note).map((a) => ({ id: a.id, text: a.note, ok: a.ok }));
    await this.#save({
      queue, copy: fresh, syncedAt: Date.now(),
      refs: Object.fromEntries(Object.entries(refs).slice(-MAX_REFS)),
      notes: [...this.saved.notes, ...notes].slice(-MAX_NOTES),
      urls: addresses(url, got.urls),
    });
  }

  #readable = (copy) => copy.format === COPY_FORMAT;

  async #problem(e) {
    if (e instanceof Refused && e.code === 'erase') {
      const { token } = this;
      const { urls, calendar } = this.saved;
      await this.#erase();
      this.erased = true;
      this.#tellErased(urls, calendar, token);
    } else if (e instanceof Refused && e.code === 'unknown') {
      this.unknown = true;
      this.sync_ = 'idle';
    } else {
      this.sync_ = 'away';
    }
  }

  // ---------- People and leaving ----------

  // Needs the home Wi-Fi: the touch screen checks the PIN. This person's changes go first.
  async switchTo(memberId, pin) {
    if (!(await this.sync()) || this.saved.queue.length) {
      if (this.erased || this.unknown) return;
      throw new Unreachable('Switching people only works on your home Wi-Fi.');
    }
    await this.#ask('switch', { member_id: memberId, pin });
  }

  pickPin(pin) {
    return this.#ask('pin', { pin });
  }

  async #ask(path, body) {
    const url = await findCalendar(this.fetch, this.saved.urls, this.saved.calendar);
    const got = await call(this.fetch, url, path, { token: this.token, body });
    await this.#save({ copy: got.snapshot, syncedAt: Date.now() });
  }

  async forgetThisPhone() {
    const { token } = this;
    const { urls, calendar } = this.saved;
    await this.#erase();
    this.#tellErased(urls, calendar, token);
  }

  async #erase() {
    this.token = null;
    this.status = 'new';
    this.sync_ = 'idle';
    this.unknown = false;
    this.saved = EMPTY;
    this.view = null;
    await this.writing.catch(() => {});
    await this.storage.removeItem('calendar');
    await this.secure.remove();
    this.#changed();
  }

  // So the touch screen can take it off its list. If it can't be reached, no harm done.
  async #tellErased(urls, calendar, token) {
    try {
      const url = await findCalendar(this.fetch, urls, calendar);
      await call(this.fetch, url, 'erased', { token, body: {} });
    } catch {
      // A parent can still disconnect it on the touch screen.
    }
  }
}
