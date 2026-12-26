// Everyone at a glance. Tap someone to see their page.

import { useState } from 'react';
import { View } from 'react-native';

import { choresOn, eventsOn, money, person } from '../data/look';
import { Avatar, Button, Card, Hint, Row, T, Title } from '../ui/parts';
import { useCalendar } from '../ui/useCalendar';
import { MyPage } from './MyPage';

export function Family({ openEvent }) {
  const { data, me, today } = useCalendar();
  const [who, setWho] = useState(null);
  if (who && person(data, who)) {
    return (
      <View style={{ gap: 8 }}>
        <Button label="‹ Family" kind="link" onPress={() => setWho(null)} style={{ alignSelf: 'flex-start', paddingHorizontal: 0 }} />
        <MyPage who={who} openEvent={openEvent} />
      </View>
    );
  }
  const line = (m) => {
    const chores = choresOn(data, today, m.id);
    const left = chores.filter((c) => c.status === 'todo').length;
    const events = eventsOn(data, today, m.id).length;
    return [
      events ? `${events} event${events === 1 ? '' : 's'} today` : 'Nothing on today',
      chores.length ? (left ? `${left} chore${left === 1 ? '' : 's'} left` : 'chores done') : null,
    ].filter(Boolean).join(' · ');
  };
  return (
    <View style={{ gap: 14 }}>
      <Title>{data.household.name}</Title>
      <Card>
        {data.members.map((m, i) => (
          <Row key={m.id} first={!i} onPress={() => setWho(m.id)} label={`${m.name}, ${line(m)}`}>
            <Avatar member={m} size={48} />
            <View style={{ flex: 1 }}>
              <T kind="strong">{m.name}{m.id === me.id ? ' (you)' : ''}</T>
              <Hint>{line(m)}</Hint>
              {!m.parent ? <Hint>{[m.shows_stars && `⭐ ${m.pet.stars}`, m.shows_money && `🪙 ${money(m.balance)}`].filter(Boolean).join('  ')}</Hint> : null}
            </View>
            <Hint style={{ fontSize: 24 }}>›</Hint>
          </Row>
        ))}
      </Card>
    </View>
  );
}
