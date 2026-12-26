// The phone's side of syncing against the real touch screen app, started on a spare port with a
// made-up family. Needs uv (the touch screen app's own tool); skipped without it.

import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, before, test } from 'node:test';

import { nowIn } from '../src/data/dates.js';
import { Store } from '../src/data/store.js';

const skip = spawnSync('uv', ['--version']).status !== 0 && 'needs uv';
const PORT = 8000 + Math.floor(Math.random() * 900) + 50;
const HOME = `http://127.0.0.1:${PORT}`;
const CODE = '246810';
let server, folder, cookie = '';

// What a parent does in the touch screen's pages.
async function form(path, fields) {
  const r = await fetch(HOME + path, {
    method: 'POST', redirect: 'manual', body: new URLSearchParams(fields), headers: { cookie },
  });
  const set = r.headers.get('set-cookie');
  if (set?.startsWith('fc_parent=')) cookie = set.split(';')[0];
  return r;
}
const page = async (path) => (await fetch(HOME + path, { headers: { cookie } })).text();

before(async () => {
  if (skip) return;
  folder = mkdtempSync(join(tmpdir(), 'family-'));
  server = spawn('uv', ['run', 'uvicorn', 'app.main:app', '--port', String(PORT), '--log-level', 'warning'], {
    cwd: join(import.meta.dirname, '../..'), stdio: ['ignore', 'inherit', 'inherit'], detached: true,
    env: { ...process.env, FC_DATABASE_URL: `sqlite:///${join(folder, 'test.db')}`, FC_TIMEZONE: 'America/New_York' },
  });
  for (let i = 0; i < 120; i += 1) {
    if (await fetch(`${HOME}/healthz`).then((r) => r.ok, () => false)) break;
    await new Promise((r) => { setTimeout(r, 500); });
  }
  await form('/setup', { household_name: 'Testers', name: 'Alex', color: '#2f6f5e', passcode: CODE, passcode_confirm: CODE });
  await form('/portal/members/new', { name: 'Sam', role: 'kid', color: '#2563eb' });
  await form('/portal/members/new', { name: 'Kim', role: 'kid', color: '#7c3aed' });
  await form('/portal/chores/new', { title: 'Feed the dog', reward: '1.50', assignee_ids: '2', schedule: 'daily' });
});

after(() => {
  if (server) process.kill(-server.pid);
  if (folder) rmSync(folder, { recursive: true, force: true });
});

function memory() {
  const kept = {};
  return {
    kept,
    storage: { getItem: async (k) => kept[k] ?? null, setItem: async (k, v) => { kept[k] = v; }, removeItem: async (k) => { delete kept[k]; } },
    secure: { get: async () => kept.token ?? null, set: async (v) => { kept.token = v; }, remove: async () => { delete kept.token; } },
  };
}

// A phone whose Wi-Fi can be turned off, or lose the answer on its way back.
async function newPhone(memberId, pin) {
  const wifi = { on: true, loseAnswers: false };
  const mem = memory();
  const deps = {
    ...mem, uuid: randomUUID,
    fetch: async (url, options) => {
      if (!wifi.on) throw new TypeError('Network request failed');
      const r = await fetch(url, options);
      if (wifi.loseAnswers && url.endsWith('/sync')) throw new TypeError('Network request failed');
      return r;
    },
  };
  const store = new Store(deps);
  await store.load();
  assert.equal(store.getSnapshot().status, 'new');
  const at = (await form('/portal/phones/new', { member_id: memberId })).headers.get('location');
  const number = /phone-number">([\d ]+)</.exec(await page(at))[1];
  const found = await store.checkCode({ urls: ['http://127.0.0.1:1', HOME], number });
  await store.connect(found, pin, 'Test phone');
  return { store, wifi, mem, deps, found, get data() { return this.store.getSnapshot().data; } };
}

test('a kid and a parent, home and away', { skip }, async () => {
  const sam = await newPhone(2, '4826');
  const mom = await newPhone(1, CODE);
  assert.equal(sam.found.need, 'new_pin');
  const { day } = nowIn('America/New_York');
  const dog = (p) => p.data.chores[day].find((c) => c.title === 'Feed the dog');
  const chore = { chore_id: dog(sam).chore_id, day, member_id: 2 };

  // Away from home: it shows on the phone at once, and waits.
  sam.wifi.on = false;
  sam.store.do('chore.done', chore);
  const item = sam.store.do('list.add', { list_id: 1, text: 'Dog food' });
  sam.store.do('list.check', { item_id: `op:${item}`, done: true });
  assert.equal(dog(sam).status, 'done');
  assert.equal(await sam.store.sync(), false);
  assert.equal(sam.store.getSnapshot().waiting, 3);
  assert.equal(sam.store.getSnapshot().sync, 'away');

  // The app is closed and opened again, still away: nothing is lost.
  await sam.store.writing;
  sam.store = new Store(sam.deps);
  await sam.store.load();
  assert.equal(dog(sam).status, 'done');
  assert.equal(sam.store.getSnapshot().waiting, 3);

  // Home, but the first answer gets lost, so everything is sent twice.
  sam.wifi.on = true;
  sam.wifi.loseAnswers = true;
  assert.equal(await sam.store.sync(), false);
  sam.wifi.loseAnswers = false;
  assert.equal(await sam.store.sync(), true);
  assert.equal(sam.store.getSnapshot().waiting, 0);
  assert.deepEqual(sam.data.lists[0].items.map((i) => [i.text, i.done]), [['Dog food', true]]);

  await mom.store.sync();
  assert.equal(mom.data.approvals.length, 1);
  mom.store.do('chore.approve', chore);
  await mom.store.sync();
  await sam.store.sync();
  assert.equal(dog(sam).status, 'approved');
  assert.equal(sam.data.members.find((m) => m.id === 2).balance, 150);

  // An item checked again by the id it had before it was synced.
  sam.store.do('list.check', { item_id: `op:${item}`, done: false });
  await sam.store.sync();
  assert.equal(sam.data.lists[0].items[0].done, false);

  // Refusals come back as a note, and what was shown goes back.
  sam.store.do('chore.done', { ...chore, day: '2020-01-01' });
  await sam.store.sync();
  assert.match(sam.store.getSnapshot().notes.at(-1).text, /too long ago/);

  // Switching people only works at home, with the right PIN.
  await assert.rejects(sam.store.switchTo(1, '9999'), /Wrong passcode/);
  sam.wifi.on = false;
  await assert.rejects(sam.store.switchTo(1, CODE), /home Wi-Fi/);
  sam.wifi.on = true;
  await sam.store.switchTo(1, CODE);
  assert.equal(sam.data.me, 1);

  // Another family's calendar at the same address never gets this phone's token.
  const { calendar } = mom.store.saved;
  mom.store.saved.calendar = 'someone else';
  assert.equal(await mom.store.sync(), false);
  mom.store.saved.calendar = calendar;

  // A lost phone erases itself, and leaves the touch screen's list.
  const list = await page('/portal/phones');
  const id = [...list.matchAll(/\/portal\/phones\/(\d+)/g)].at(-1)[1]; // Sam's is last in the list
  await form(`/portal/phones/${id}/disconnect`, {});
  await sam.store.sync();
  assert.equal(sam.store.getSnapshot().erased, true);
  assert.equal(sam.data, null);
  assert.deepEqual(sam.mem.kept, {});
  await new Promise((r) => { setTimeout(r, 500); });
  assert.doesNotMatch(await page('/portal/phones'), /not erased yet/);
});
