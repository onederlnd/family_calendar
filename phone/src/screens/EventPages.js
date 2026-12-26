// Looking at an event, and the form for adding or changing one.

import { useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Switch, Text, View } from 'react-native';

import { addDays, addMonths, clock, daysBetween, fromMinutes, minutes, shortDate } from '../data/dates';
import { canChange, person } from '../data/look';
import { when } from '../ui/EventRow';
import { Ask, Avatar, Button, Card, Chip, Field, Hint, PageHead, Row, T, Title } from '../ui/parts';
import { color, font } from '../ui/theme';
import { useCalendar } from '../ui/useCalendar';
import { MonthGrid } from './Calendar';

// A repeating event asks which of its times a change is for.
const scopes = (word, act, kind) => [
  { label: `${word} Just This One`, kind, onPress: () => act('one') },
  { label: `${word} This and Later`, kind, onPress: () => act('following') },
  { label: `${word} All of Them`, kind, onPress: () => act('all') },
];

export function EventView({ event, onClose, onEdit }) {
  const { data, store } = useCalendar();
  const [ask, setAsk] = useState(null);
  const who = event.member_ids.map((id) => person(data, id)).filter(Boolean);
  const remove = (scope) => {
    store.do('event.delete', { event_id: event.id, occ: event.occ, seen: event.edited, scope });
    onClose();
  };
  const askRemove = () => setAsk(event.occ
    ? { title: 'Delete Which Ones?', choices: scopes('Delete', remove, 'danger') }
    : { title: `Delete ${event.title}?`, choices: [{ label: 'Delete', kind: 'danger', onPress: () => remove('all') }] });
  return (
    <ScrollView contentContainerStyle={{ gap: 12 }}>
      <Text style={{ fontSize: 44 }}>{event.icon}</Text>
      <Title>{event.title}</Title>
      <T kind="strong">{shortDate(event.start_date)}{event.end_date > event.start_date ? ` to ${shortDate(event.end_date)}` : ''} · {when(event, event.start_date)}</T>
      {event.repeats ? <Hint>{event.repeats}</Hint> : null}
      {event.location ? <T>📍 {event.location}</T> : null}
      {event.notes ? <T>{event.notes}</T> : null}
      <View style={styles.wrap}>
        {who.map((m) => <View key={m.id} style={styles.who}><Avatar member={m} size={32} /><T>{m.name}</T></View>)}
        {!who.length ? <T>For everyone</T> : null}
      </View>
      {event.unsynced ? <Hint>Not on the touch screen yet. It goes there when you're on your home Wi-Fi.</Hint> : null}
      {canChange(data, event) ? (
        <>
          <Button label="Edit" kind="primary" onPress={onEdit} />
          <Button label="Delete" kind="danger" onPress={askRemove} />
        </>
      ) : <Hint>{event.read_only ? 'This one can only be changed in Google Calendar.' : 'Only they or a parent can change this.'}</Hint>}
      <Button label="Close" kind="link" onPress={onClose} />
      <Ask ask={ask} onClose={() => setAsk(null)} />
    </ScrollView>
  );
}

const REPEATS = [['none', 'Never'], ['daily', 'Every Day'], ['weekdays', 'Weekdays'], ['weekly', 'Weekly'], ['biweekly', 'Every 2 Weeks'], ['monthly', 'Monthly']];

function blank(day, today, time, me) {
  const start = day === today ? Math.min((Math.floor(minutes(time) / 60) + 1) * 60, 22 * 60) : 9 * 60;
  return {
    title: '', location: '', notes: '', all_day: false, start_date: day, end_date: day,
    start_time: fromMinutes(start), end_time: fromMinutes(start + 60), member_ids: [me.id], repeat: 'none',
  };
}

export function EventForm({ event, day, onClose }) {
  const { data, me, store, today, time } = useCalendar();
  const [f, setF] = useState(() => (event ? {
    title: event.title, location: event.location, notes: event.notes, all_day: event.all_day,
    start_date: event.start_date, end_date: event.end_date,
    start_time: event.start_time || '09:00', end_time: event.end_time || '10:00', member_ids: event.member_ids,
  } : blank(day, today, time, me)));
  const [picking, setPicking] = useState(null); // start_date | end_date | start_time | end_time
  const [error, setError] = useState('');
  const [ask, setAsk] = useState(null);
  const set = (changes) => { setF({ ...f, ...changes }); setError(''); };
  const toggle = (id) => set({ member_ids: f.member_ids.includes(id) ? f.member_ids.filter((m) => m !== id) : [...f.member_ids, id] });

  // Moving the start keeps the event as long as it was.
  const setStartDate = (d) => set({ start_date: d, end_date: addDays(d, daysBetween(f.start_date, f.end_date)) });
  const setStartTime = (t) => {
    const length = daysBetween(f.start_date, f.end_date) * 1440 + minutes(f.end_time) - minutes(f.start_time);
    const end = minutes(t) + Math.max(5, length);
    set({ start_time: t, end_time: fromMinutes(end % 1440), end_date: addDays(f.start_date, Math.floor(end / 1440)) });
  };
  // An end that's earlier than the start means the next day ("10 PM to 1 AM").
  const setEndTime = (t) => {
    const long = daysBetween(f.start_date, f.end_date) > 1;
    set({ end_time: t, ...(!long && { end_date: minutes(t) <= minutes(f.start_time) ? addDays(f.start_date, 1) : f.start_date }) });
  };

  const save = () => {
    const title = f.title.trim();
    if (!title) { setError('Give the event a name.'); return; }
    if (f.end_date < f.start_date) { setError("The last day can't be before the first."); return; }
    if (!me.parent && f.member_ids.length && !f.member_ids.includes(me.id)) {
      setError('Pick yourself too, or nobody to make it for everyone.');
      return;
    }
    const fields = { ...f, title };
    if (!event) {
      store.do('event.add', fields);
      onClose();
      return;
    }
    const change = (scope) => {
      store.do('event.edit', { ...fields, event_id: event.id, occ: event.occ, seen: event.edited, icon: event.picked_icon, scope });
      onClose();
    };
    if (event.occ) setAsk({ title: 'Change Which Ones?', choices: scopes('Change', change) });
    else change('all');
  };

  const pickDate = picking === 'start_date' || picking === 'end_date';
  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <PageHead title={event ? 'Edit Event' : 'New Event'} onBack={onClose}
        right={<Button label="Save" kind="link" onPress={save} style={{ width: 72, paddingHorizontal: 8 }} />} />
      <ScrollView contentContainerStyle={{ padding: 18, gap: 18 }} keyboardShouldPersistTaps="handled">
        <Field label="What" value={f.title} onChangeText={(title) => set({ title })} placeholder="Soccer practice" maxLength={200} error={error} autoFocus={!event} />

        <View style={{ gap: 8 }}>
          <T kind="strong">Who</T>
          <View style={styles.wrap}>
            {data.members.map((m) => <Chip key={m.id} label={m.name} tone={m.color} on={f.member_ids.includes(m.id)} onPress={() => toggle(m.id)}><Avatar member={m} size={30} /></Chip>)}
          </View>
          {!f.member_ids.length ? <Hint>Nobody picked: it's for everyone.</Hint> : null}
        </View>

        <Card>
          <Row first>
            <T kind="strong" style={{ flex: 1 }}>All Day</T>
            <Switch accessibilityLabel="All day" value={f.all_day} onValueChange={(all_day) => set({ all_day, ...(!all_day && { end_date: f.start_date }) })}
              trackColor={{ true: color.accent, false: '#d9cfbf' }} thumbColor="#fff" />
          </Row>
          <When label={f.all_day ? 'First Day' : 'Day'} value={shortDate(f.start_date)} onPress={() => setPicking(picking === 'start_date' ? null : 'start_date')} on={picking === 'start_date'} />
          {f.all_day ? <When label="Last Day" value={shortDate(f.end_date)} onPress={() => setPicking(picking === 'end_date' ? null : 'end_date')} on={picking === 'end_date'} /> : null}
          {pickDate ? <DatePicker key={picking} value={f[picking]} today={today} onPick={(d) => { if (picking === 'start_date') setStartDate(d); else set({ end_date: d }); setPicking(null); }} /> : null}
          {!f.all_day ? (
            <>
              <When label="Starts" value={clock(f.start_time)} onPress={() => setPicking(picking === 'start_time' ? null : 'start_time')} on={picking === 'start_time'} />
              {picking === 'start_time' ? <TimePicker value={f.start_time} onPick={setStartTime} /> : null}
              <When label="Ends" value={`${clock(f.end_time)}${f.end_date > f.start_date ? ` ${shortDate(f.end_date).split(',')[0]}` : ''}`} onPress={() => setPicking(picking === 'end_time' ? null : 'end_time')} on={picking === 'end_time'} />
              {picking === 'end_time' ? <TimePicker value={f.end_time} onPick={setEndTime} /> : null}
            </>
          ) : null}
        </Card>

        {!event ? (
          <View style={{ gap: 8 }}>
            <T kind="strong">Repeats</T>
            <View style={styles.wrap}>{REPEATS.map(([key, label]) => <Chip key={key} label={label} on={f.repeat === key} onPress={() => set({ repeat: key })} />)}</View>
            {f.repeat !== 'none' ? <Hint>The other days show up here after it syncs with the touch screen.</Hint> : null}
          </View>
        ) : event.repeats ? <Hint>{event.repeats}. To change how it repeats, use the touch screen.</Hint> : null}

        <Field label="Where" value={f.location} onChangeText={(location) => set({ location })} maxLength={200} />
        <Field label="Notes" value={f.notes} onChangeText={(notes) => set({ notes })} maxLength={2000} multiline style={{ minHeight: 90, textAlignVertical: 'top' }} />
        <Button label="Save" kind="primary" onPress={save} />
      </ScrollView>
      <Ask ask={ask} onClose={() => setAsk(null)} />
    </KeyboardAvoidingView>
  );
}

function When({ label, value, onPress, on }) {
  return (
    <Row onPress={onPress} label={`${label}: ${value}. Change`}>
      <T kind="strong" style={{ flex: 1 }}>{label}</T>
      <T style={{ color: color.accent, fontFamily: on ? font.heavy : font.bold }}>{value}</T>
    </Row>
  );
}

function DatePicker({ value, today, onPick }) {
  const [month, setMonth] = useState(value);
  return <MonthGrid month={month} day={value} today={today} onMove={(n) => setMonth(addMonths(month, n))} onPick={onPick} />;
}

// Hours, then minutes in fives, then AM or PM: all on show, nothing to scroll or spin.
function TimePicker({ value, onPick }) {
  const h = Number(value.slice(0, 2));
  const m = Number(value.slice(3));
  const pm = h >= 12;
  const pick = (hour12, minute, isPm) => onPick(fromMinutes(((hour12 % 12) + (isPm ? 12 : 0)) * 60 + minute));
  const hour12 = h % 12 || 12;
  return (
    <View style={{ gap: 10, paddingBottom: 12 }}>
      <View style={styles.wrap}>
        <Chip label="AM" on={!pm} onPress={() => pick(hour12, m, false)} />
        <Chip label="PM" on={pm} onPress={() => pick(hour12, m, true)} />
      </View>
      <Cells label="Hour" values={[12, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]} on={hour12} text={String} onPick={(n) => pick(n, m, pm)} />
      <Cells label="Minutes" values={[0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55]} on={m} text={(n) => `:${String(n).padStart(2, '0')}`} onPick={(n) => pick(hour12, n, pm)} />
    </View>
  );
}

function Cells({ label, values, on, text, onPick }) {
  return (
    <View style={styles.cells} accessibilityLabel={label}>
      {values.map((v) => (
        <Pressable key={v} accessibilityRole="button" accessibilityState={{ selected: v === on }} onPress={() => onPick(v)} style={[styles.cell, v === on && styles.cellOn]}>
          <Text style={[styles.cellText, v === on && { color: '#fff' }]}>{text(v)}</Text>
        </Pressable>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  who: { flexDirection: 'row', alignItems: 'center', gap: 8, marginRight: 8 },
  cells: { flexDirection: 'row', flexWrap: 'wrap', backgroundColor: color.bg, borderRadius: 14, padding: 4 },
  cell: { width: `${100 / 6}%`, minHeight: 46, alignItems: 'center', justifyContent: 'center', borderRadius: 12 },
  cellOn: { backgroundColor: color.accent },
  cellText: { fontFamily: font.bold, fontSize: 17, color: color.ink },
});
