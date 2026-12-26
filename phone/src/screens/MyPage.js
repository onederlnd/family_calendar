// "My Page": what's on today, chores, routines, and for parents, what's waiting for them.
// Tapping someone on the Family page shows this too, for them (and only a parent can tick there).

import { Fragment } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { clock, dayTitle, minutes } from '../data/dates';
import { birthdaysOn, choresOn, eventsOn, money, person, PET_PICTURES, routinesOn, tooOld } from '../data/look';
import { EventRow } from '../ui/EventRow';
import { Avatar, Button, Card, Heading, Hint, Row, T, Tick, Title } from '../ui/parts';
import { color, font, tint } from '../ui/theme';
import { useCalendar } from '../ui/useCalendar';

export function MyPage({ who, openEvent, openPet, openLists }) {
  const { data, me, store, today, time } = useCalendar();
  const member = who ? person(data, who) : me;
  const mine = member.id === me.id;
  const mayTick = mine || me.parent;
  const events = eventsOn(data, today, member.id);
  const birthdays = birthdaysOn(data, today);
  const chores = choresOn(data, today, member.id);
  const jobs = mine && !me.parent ? choresOn(data, today, null) : [];
  const school = (data.school[today] || []).filter((n) => n.who.includes(member.name));

  return (
    <View style={{ gap: 14 }}>
      <View style={styles.hello}>
        <Avatar member={member} size={56} />
        <View style={{ flex: 1 }}>
          <Title>{mine ? `Hi, ${member.name}!` : member.name}</Title>
          {member.home ? <Hint>{member.home}</Hint> : null}
        </View>
      </View>

      {!member.parent ? <Stars data={data} member={member} openPet={mine ? openPet : null} /> : null}
      {mine && me.parent ? <Approvals data={data} store={store} /> : null}
      {tooOld(data, today) ? <Card><T>It's been a while! Open the app on your home Wi-Fi to see new chores and routines.</T></Card> : null}

      <Card>
        <Heading style={styles.head}>Today</Heading>
        {birthdays.map((m) => <T key={m.id} style={styles.note}>🎂 {m.id === me.id ? "It's your birthday!" : `It's ${m.name}'s birthday!`}</T>)}
        {school.map((n) => <T key={n.text} style={styles.note}>{n.kind === 'off' ? '' : '🏫 '}{n.text}</T>)}
        {events.map((e) => <EventRow key={`${e.id}${e.occ}`} data={data} event={e} day={today} onPress={() => openEvent(e)} />)}
        {!events.length && !birthdays.length ? <Hint style={styles.note}>Nothing on the calendar.</Hint> : null}
      </Card>

      {mine && me.parent && openLists ? <FirstList list={data.lists[0]} onPress={openLists} /> : null}

      <Routines data={data} store={store} member={member} today={today} time={time} mayTick={mayTick} />
      <Chores title={mine ? 'My Chores' : 'Chores'} chores={chores} store={store} mayTick={mayTick} today={today} member={member} />
      {jobs.length ? <Chores title="Up for Grabs" chores={jobs} store={store} mayTick today={today} member={member} data={data} /> : null}
    </View>
  );
}

// The first list (groceries, unless they moved it) at a glance.
function FirstList({ list, onPress }) {
  const items = list ? list.items.filter((i) => !i.done) : [];
  if (!items.length) return null;
  return (
    <Card>
      <Row first onPress={onPress} label={`${list.name}, ${items.length} to get`}>
        <View style={{ flex: 1 }}>
          <Heading>{list.name}</Heading>
          <Hint numberOfLines={2}>{items.map((i) => i.text).join(', ')}</Hint>
        </View>
        <Hint style={{ fontSize: 24 }}>›</Hint>
      </Row>
    </Card>
  );
}

function Stars({ data, member, openPet }) {
  const { pet } = member;
  const goal = member.goal && member.shows_money ? member.goal : null;
  return (
    <Card style={{ gap: 10 }}>
      <View style={styles.stars}>
        {member.shows_stars && pet?.kind ? (
          <View style={[styles.pet, { backgroundColor: tint(member.color, 0.14) }]}>
            <Text style={styles.hat}>{pet.hat || ' '}</Text>
            <Text style={{ fontSize: 40, lineHeight: 48 }}>{PET_PICTURES[pet.kind]}</Text>
          </View>
        ) : null}
        <View style={{ flex: 1 }}>
          {member.shows_stars ? <T style={styles.big}>⭐ {pet.to_spend} to spend</T> : null}
          {member.shows_stars && pet?.kind ? <Hint>{pet.name} is level {pet.level}. {pet.to_next} more for {pet.next_unlock}.</Hint> : null}
          {member.shows_money ? <T style={member.shows_stars ? styles.moneySmall : styles.big}>🪙 {money(member.balance)}</T> : null}
          {goal ? <Hint>Saving for {goal.name}: {money(goal.target)}</Hint> : null}
        </View>
      </View>
      {openPet && member.shows_stars ? <Button label={pet?.kind ? `Visit ${pet.name}` : 'Pick a Pet'} onPress={openPet} /> : null}
      {data.jar && member.shows_stars ? (
        <View style={{ gap: 4 }}>
          <View style={styles.bar}><View style={[styles.barFill, { width: `${data.jar.pct}%` }]} /></View>
          <Hint>Family jar: {data.jar.filled} of {data.jar.goal} stars for {data.jar.reward}</Hint>
        </View>
      ) : null}
    </Card>
  );
}

function Approvals({ data, store }) {
  if (!data.approvals.length) return null;
  return (
    <Card>
      <Heading style={styles.head}>Needs You</Heading>
      {data.approvals.map((a, i) => {
        const kid = person(data, a.done_by);
        const ref = { chore_id: a.chore_id, day: a.day, member_id: a.member_id };
        return (
          <Row key={a.key} first={!i} style={{ flexWrap: 'wrap' }}>
            {kid ? <Avatar member={kid} size={40} /> : null}
            <View style={{ flex: 1, minWidth: 130 }}>
              <T kind="strong">{a.title}</T>
              <Hint>{kid ? kid.name : 'Someone'}{a.reward ? ` · ${money(a.reward)}` : ''}</Hint>
            </View>
            <View style={{ flexDirection: 'row', gap: 8 }}>
              <Button label="Not Yet" onPress={() => store.do('chore.send_back', ref)} style={styles.small} />
              <Button label="Approve" kind="primary" onPress={() => store.do('chore.approve', ref)} style={styles.small} />
            </View>
          </Row>
        );
      })}
    </Card>
  );
}

function Chores({ title, chores, store, mayTick, today, member, data }) {
  if (!chores.length) return null;
  const sub = (c) => {
    if (c.status === 'approved') return 'Approved';
    const by = data && c.done_by && c.done_by !== member.id ? person(data, c.done_by)?.name : null;
    if (c.status === 'done') return by ? `${by} did it` : 'Waiting for a parent';
    const pay = [c.reward && money(c.reward), c.stars && member.shows_stars && `${c.stars} ⭐`].filter(Boolean).join(' · ');
    return c.day < today ? [`From ${dayTitle(c.day, today)}`, pay].filter(Boolean).join(' · ') : pay;
  };
  return (
    <Card>
      <Heading style={styles.head}>{title}</Heading>
      {chores.map((c, i) => {
        const others = c.done_by && c.done_by !== member.id;
        return (
          <Tick
            key={c.key} first={!i} title={c.title} sub={sub(c)} done={c.status !== 'todo'} waiting={c.status === 'done'}
            disabled={!mayTick || c.status === 'approved' || !!others}
            onPress={() => store.do(c.status === 'todo' ? 'chore.done' : 'chore.undo', { chore_id: c.chore_id, day: c.day, member_id: c.member_id })}
          />
        );
      })}
    </Card>
  );
}

// The routine for this time of day is open; the others show as one line.
function Routines({ data, store, member, today, time, mayTick }) {
  const routines = routinesOn(data, today, member.id);
  const { morning_until: noon, bedtime_from: bedtime } = data.household;
  const isNow = (r) => (r.period === 'morning' ? minutes(time) < minutes(noon) : r.period === 'bedtime' ? minutes(time) >= minutes(bedtime) : true);
  return routines.map((r) => {
    const done = r.steps.filter((s) => s.done).length;
    return (
      <Card key={r.period}>
        <View style={[styles.routine, isNow(r) && styles.head]}>
          <Heading style={{ flex: 1 }}>{r.icon} {r.name} Routine</Heading>
          <Hint>{done === r.steps.length ? 'All done!' : `${done} of ${r.steps.length}`}{!isNow(r) && r.period === 'bedtime' ? ` · ${clock(bedtime)}` : ''}</Hint>
        </View>
        {isNow(r) ? r.steps.map((s, i) => (
          <Fragment key={s.id}>
            <Tick first={!i} title={s.title} picture={s.icon} done={s.done} disabled={!mayTick}
              onPress={() => store.do('routine.tick', { step_id: s.id, member_id: member.id, day: today, period: r.period, done: !s.done })} />
          </Fragment>
        )) : null}
      </Card>
    );
  });
}

const styles = StyleSheet.create({
  hello: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  head: { marginBottom: 6 },
  note: { paddingVertical: 6 },
  stars: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  pet: { width: 88, height: 88, borderRadius: 44, alignItems: 'center', justifyContent: 'center' },
  hat: { fontSize: 22, lineHeight: 26, marginBottom: -8, zIndex: 1 },
  big: { fontFamily: font.heavy, fontSize: 21, lineHeight: 28 },
  moneySmall: { fontFamily: font.bold },
  bar: { height: 12, borderRadius: 6, backgroundColor: color.line, overflow: 'hidden' },
  barFill: { height: 12, borderRadius: 6, backgroundColor: color.gold },
  small: { minHeight: 48, paddingHorizontal: 14 },
  routine: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 32 },
});
