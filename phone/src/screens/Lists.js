// Groceries, to-dos and any other shared list.

import { useState } from 'react';
import { StyleSheet, TextInput, View } from 'react-native';

import { person } from '../data/look';
import { Button, Card, Chip, Heading, Hint, T, Tick, Title } from '../ui/parts';
import { color, font } from '../ui/theme';
import { useCalendar } from '../ui/useCalendar';

export function Lists() {
  const { data, store } = useCalendar();
  const [picked, setPicked] = useState(null);
  const [text, setText] = useState('');
  const list = data.lists.find((l) => l.id === picked) || data.lists[0];
  if (!list) return <><Title>Lists</Title><T>A parent can add a list on the touch screen.</T></>;

  const todo = list.items.filter((i) => !i.done);
  const done = list.items.filter((i) => i.done);
  const add = (what) => {
    const clean = what.trim().replace(/\s+/g, ' ').slice(0, 120);
    if (clean) store.do('list.add', { list_id: list.id, text: clean });
    setText('');
  };
  const sections = [...new Set(todo.map((i) => i.section))];

  return (
    <View style={{ gap: 14 }}>
      <Title>Lists</Title>
      <View style={styles.wrap}>
        {data.lists.map((l) => {
          const n = l.items.filter((i) => !i.done).length;
          return <Chip key={l.id} label={n ? `${l.name} ${n}` : l.name} on={l.id === list.id} onPress={() => setPicked(l.id)} />;
        })}
      </View>
      <View style={styles.add}>
        <TextInput accessibilityLabel={`Add to ${list.name}`} value={text} onChangeText={setText} placeholder={`Add to ${list.name}`} placeholderTextColor={color.muted}
          onSubmitEditing={() => add(text)} submitBehavior="submit" returnKeyType="done" maxLength={120} style={styles.input} />
        <Button label="Add" kind="primary" disabled={!text.trim()} onPress={() => add(text)} />
      </View>
      {list.quick.length ? (
        <View style={styles.wrap}>{list.quick.slice(0, 8).map((q) => <Chip key={q} label={`+ ${q}`} onPress={() => add(q)} />)}</View>
      ) : null}
      {todo.length ? (
        <Card>
          {sections.map((name) => {
            const items = todo.filter((i) => i.section === name);
            return (
              <View key={name}>
                {name ? <Hint style={styles.section}>{items[0].pic} {name}</Hint> : null}
                {items.map((i, n) => <Tick key={i.id} first={!n} title={i.text} sub={person(data, i.member_id)?.name} onPress={() => store.do('list.check', { item_id: i.id, done: true })} />)}
              </View>
            );
          })}
        </Card>
      ) : <Card><T>{done.length ? 'All done!' : 'Nothing on this list yet.'}</T></Card>}
      {done.length ? (
        <Card>
          <Heading style={{ marginBottom: 4 }}>Got It</Heading>
          {done.map((i, n) => <Tick key={i.id} first={!n} done title={i.text} onPress={() => store.do('list.check', { item_id: i.id, done: false })} />)}
          <Button label="Clear These" kind="link" onPress={() => done.forEach((i) => store.do('list.remove', { item_id: i.id }))} />
        </Card>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  add: { flexDirection: 'row', gap: 8 },
  input: { flex: 1, minWidth: 0, minHeight: 52, borderRadius: 26, backgroundColor: color.surface, borderWidth: 2, borderColor: color.line, paddingHorizontal: 18, fontFamily: font.regular, fontSize: 17, color: color.ink },
  section: { fontFamily: font.heavy, marginTop: 8 },
});
