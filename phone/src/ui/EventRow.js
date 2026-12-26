// One event in a day's list, striped with the color of whoever it's for.

import { StyleSheet, Text, View } from 'react-native';

import { clock } from '../data/dates';
import { person } from '../data/look';
import { Hint, Row, T } from './parts';
import { color, tint } from './theme';

export function when(e, day) {
  if (e.all_day) return 'All day';
  if (e.start_date < day) return e.end_date > day ? 'All day' : `Until ${clock(e.end_time)}`;
  return e.end_date > day ? `From ${clock(e.start_time)}` : `${clock(e.start_time)} to ${clock(e.end_time)}`;
}

export function EventRow({ data, event, day, onPress }) {
  const who = event.member_ids.map((id) => person(data, id)).filter(Boolean);
  const owner = who[0] || person(data, event.owner);
  const tone = owner ? owner.color : color.accent;
  const names = who.length ? who.map((m) => m.name).join(', ') : owner ? owner.name : 'Everyone';
  return (
    <Row onPress={onPress} label={`${event.title}, ${when(event, day)}, ${names}`} first style={[styles.event, { backgroundColor: tint(tone, 0.1), borderLeftColor: tone }]}>
      <Text style={styles.icon}>{event.icon}</Text>
      <View style={{ flex: 1 }}>
        <T kind="strong">{event.title}</T>
        <Hint>{when(event, day)} · {names}{event.location ? ` · ${event.location}` : ''}</Hint>
      </View>
      {event.unsynced ? <Hint accessibilityLabel="Not synced yet">↻</Hint> : null}
    </Row>
  );
}

const styles = StyleSheet.create({
  event: { borderLeftWidth: 5, borderRadius: 12, paddingHorizontal: 12, marginBottom: 8 },
  icon: { fontSize: 22 },
});
