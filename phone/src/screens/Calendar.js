// The family's calendar: a month to tap around in, and the picked day underneath.

import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { addMonths, dayNumber, dayTitle, monthTitle, monthWeeks, shortDate } from '../data/dates';
import { birthdaysOn, eventsOn, person } from '../data/look';
import { EventRow } from '../ui/EventRow';
import { Button, Card, Chip, Heading, Hint, T } from '../ui/parts';
import { color, font } from '../ui/theme';
import { useCalendar } from '../ui/useCalendar';

export function Calendar({ openEvent, newEvent }) {
  const { data, me, today } = useCalendar();
  const [day, setDay] = useState(today);
  const [month, setMonth] = useState(today);
  const [onlyMe, setOnlyMe] = useState(false);
  const who = onlyMe ? me.id : null;
  const events = eventsOn(data, day, who);
  const move = (n) => {
    const next = addMonths(month, n);
    setMonth(next);
    setDay(next.slice(0, 7) === today.slice(0, 7) ? today : next);
  };

  return (
    <View style={{ gap: 14 }}>
      <View style={styles.chips}>
        <Chip label="Everyone" on={!onlyMe} onPress={() => setOnlyMe(false)} />
        <Chip label="Just Me" on={onlyMe} onPress={() => setOnlyMe(true)} />
      </View>
      <Card style={{ paddingHorizontal: 8 }}>
        <MonthGrid month={month} day={day} today={today} onMove={move} onPick={setDay}
          dots={(d) => dots(data, eventsOn(data, d, who))} />
      </Card>
      <View>
        <Heading style={{ marginBottom: 8 }}>{dayTitle(day, today)}{Math.abs(Date.parse(day) - Date.parse(today)) < 7 * 864e5 ? `, ${shortDate(day).split(', ')[1]}` : ''}</Heading>
        {birthdaysOn(data, day).map((m) => <T key={m.id} style={{ paddingBottom: 8 }}>🎂 {m.name}'s birthday</T>)}
        {(data.school[day] || []).filter((n) => n.kind === 'off').map((n) => <T key={n.text + n.who} style={{ paddingBottom: 8 }}>{n.text} · {n.who.join(', ')}</T>)}
        {data.pickups.filter((p) => p.day === day).map((p) => <T key={p.name} style={{ paddingBottom: 8 }}>{p.icon} {p.name} pickup</T>)}
        {events.map((e) => <EventRow key={`${e.id}${e.occ}`} data={data} event={e} day={day} onPress={() => openEvent(e)} />)}
        {!events.length ? <Hint style={{ paddingBottom: 8 }}>Nothing planned.</Hint> : null}
      </View>
      <Button label="Add Event" kind="primary" onPress={() => newEvent(day)} />
    </View>
  );
}

function dots(data, events) {
  const tones = events.map((e) => (person(data, e.member_ids[0]) || person(data, e.owner))?.color || color.accent);
  return [...new Set(tones)].slice(0, 4);
}

export function MonthGrid({ month, day, today, onMove, onPick, dots: dotsFor = () => [] }) {
  return (
    <View>
      <View style={styles.monthHead}>
        <Arrow mark="‹" name="Month before" onPress={() => onMove(-1)} />
        <T kind="heading" style={{ flex: 1, textAlign: 'center' }} accessibilityRole="header">{monthTitle(month)}</T>
        <Arrow mark="›" name="Next month" onPress={() => onMove(1)} />
      </View>
      <View style={styles.week}>
        {['S', 'M', 'T', 'W', 'T', 'F', 'S'].map((d, i) => <Text key={i} style={styles.weekday}>{d}</Text>)}
      </View>
      {monthWeeks(month).map((week) => (
        <View key={week[0]} style={styles.week}>
          {week.map((d) => {
            const inMonth = d.slice(0, 7) === month.slice(0, 7);
            const tones = inMonth ? dotsFor(d) : [];
            const on = d === day;
            return (
              <Pressable key={d} accessibilityRole="button" accessibilityState={{ selected: on }}
                accessibilityLabel={`${shortDate(d)}${tones.length ? ', has events' : ''}`} onPress={() => onPick(d)} style={styles.cell}>
                <View style={[styles.number, d === today && styles.today, on && styles.picked]}>
                  <Text allowFontScaling={false} style={[styles.numberText, !inMonth && { color: '#a89d8e' }, on && { color: '#fff' }]}>{dayNumber(d)}</Text>
                </View>
                <View style={styles.dots}>{tones.map((t) => <View key={t} style={[styles.dot, { backgroundColor: t }]} />)}</View>
              </Pressable>
            );
          })}
        </View>
      ))}
    </View>
  );
}

function Arrow({ mark, name, onPress }) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={name} onPress={onPress} style={styles.arrow}>
      <Text allowFontScaling={false} style={styles.arrowText}>{mark}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  chips: { flexDirection: 'row', gap: 8 },
  monthHead: { flexDirection: 'row', alignItems: 'center' },
  arrow: { width: 52, height: 52, alignItems: 'center', justifyContent: 'center' },
  arrowText: { fontFamily: font.heavy, fontSize: 34, lineHeight: 40, color: color.accent },
  week: { flexDirection: 'row' },
  weekday: { flex: 1, textAlign: 'center', fontFamily: font.bold, fontSize: 14, color: color.muted, paddingVertical: 4 },
  cell: { flex: 1, alignItems: 'center', minHeight: 48, paddingTop: 2 },
  number: { width: 34, height: 34, borderRadius: 17, alignItems: 'center', justifyContent: 'center' },
  today: { backgroundColor: color.soft },
  picked: { backgroundColor: color.accent },
  numberText: { fontFamily: font.bold, fontSize: 16, color: color.ink },
  dots: { flexDirection: 'row', gap: 3, height: 8, marginTop: 2 },
  dot: { width: 6, height: 6, borderRadius: 3 },
});
