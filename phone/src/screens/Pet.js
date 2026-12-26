// A kid's pet: pick one, dress it up, and spend stars in the shop.

import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { PET_PICTURES } from '../data/look';
import { Button, Card, Chip, Hint, T, Title } from '../ui/parts';
import { color, font, shadow, tint } from '../ui/theme';
import { useCalendar } from '../ui/useCalendar';

const SHELVES = [['room', 'For the Room'], ['hat', 'Hats'], ['neck', 'To Wear'], ['wall', 'Wallpaper']];

export function Pet() {
  const { data, me, store, sync } = useCalendar();
  const [changing, setChanging] = useState(false);
  const [shelf, setShelf] = useState('room');
  const { pet } = me;

  if (!pet.kind || changing) {
    return (
      <View style={{ gap: 14 }}>
        <Title>Pick Your Pet</Title>
        <View style={styles.grid}>
          {data.pet_kinds.map((k) => (
            <Pressable key={k.kind} accessibilityRole="button" accessibilityLabel={k.label} style={({ pressed }) => [styles.kind, pressed && { opacity: 0.6 }]}
              onPress={() => { store.do('pet.pick', { kind: k.kind }); setChanging(false); }}>
              <Text style={{ fontSize: 56, lineHeight: 68 }}>{PET_PICTURES[k.kind]}</Text>
              <T kind="strong">{k.label}</T>
            </Pressable>
          ))}
        </View>
        {pet.kind ? <Button label="Keep My Pet" kind="link" onPress={() => setChanging(false)} /> : null}
      </View>
    );
  }

  const shop = data.shop;
  const room = shop ? shop.items.filter((i) => i.kind === 'room' && i.on) : [];
  const wall = shop?.items.find((i) => i.kind === 'wall' && i.on);
  return (
    <View style={{ gap: 14 }}>
      <Title>{pet.name}</Title>
      <View style={[styles.room, { backgroundColor: tint(me.color, 0.16) }]} accessible accessibilityLabel={`${pet.name}'s room`}>
        {wall ? <Text style={styles.wall}>{`${wall.pic}  `.repeat(18)}</Text> : null}
        <View style={{ alignItems: 'center' }}>
          <Text style={styles.hat}>{pet.hat || ' '}</Text>
          <Text style={{ fontSize: 84, lineHeight: 100 }}>{PET_PICTURES[pet.kind]}</Text>
          <Text style={styles.neck}>{pet.neck || ' '}</Text>
        </View>
        <View style={styles.floor}>{room.map((i) => <Text key={i.id} style={{ fontSize: 30, lineHeight: 38 }}>{i.pic}</Text>)}</View>
      </View>

      <Card style={{ gap: 6 }}>
        <T style={styles.stars}>⭐ {pet.to_spend} to spend</T>
        <View style={styles.bar}><View style={[styles.barFill, { width: `${pet.pct}%` }]} /></View>
        <Hint>Level {pet.level}. {pet.to_next} more stars for {pet.next_unlock}. Spending never lowers the level.</Hint>
      </Card>

      {shop?.gift ? (
        <Card style={{ gap: 10 }}>
          <T kind="strong">🎁 A gift for {pet.name}!</T>
          {sync === 'away' ? <Hint>It opens on your home Wi-Fi.</Hint> : <Button label="Unwrap It" kind="primary" onPress={() => store.do('pet.gift')} />}
        </Card>
      ) : null}

      {shop ? (
        <>
          <View style={styles.wrap}>
            {SHELVES.filter(([key]) => shop.items.some((i) => i.kind === key)).map(([key, label]) => <Chip key={key} label={label} on={shelf === key} onPress={() => setShelf(key)} />)}
          </View>
          <View style={styles.grid}>
            {shop.items.filter((i) => i.kind === shelf).map((i) => <Item key={i.id} item={i} pet={pet} store={store} />)}
          </View>
        </>
      ) : <Hint>{pet.name}'s shop opens after your phone syncs.</Hint>}
      <Button label="Pick a Different Pet" kind="link" onPress={() => setChanging(true)} />
    </View>
  );
}

function Item({ item, pet, store }) {
  const locked = !item.own && pet.level < item.level;
  const short = Math.max(0, item.price - pet.to_spend);
  const word = item.own ? (item.on ? 'Put Away' : 'Use It') : locked ? `Level ${item.level}` : short ? `${short} more ⭐` : `Buy ⭐ ${item.price}`;
  const press = () => (item.own ? store.do('pet.use', { item: item.id, on: !item.on }) : store.do('pet.buy', { item: item.id }));
  return (
    <View style={styles.item}>
      <Text style={{ fontSize: 36, lineHeight: 44, opacity: locked ? 0.4 : 1 }}>{item.pic}</Text>
      <T kind="strong" style={{ textAlign: 'center' }}>{item.name}</T>
      {!item.own && (locked || short) ? <Hint style={styles.cant}>{word}</Hint>
        : <Button label={word} kind={item.own ? 'plain' : 'primary'} onPress={press} style={styles.itemButton} />}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  kind: { flexGrow: 1, flexBasis: '46%', alignItems: 'center', gap: 4, backgroundColor: color.surface, borderRadius: 20, paddingVertical: 16, ...shadow },
  room: { borderRadius: 24, minHeight: 230, alignItems: 'center', justifyContent: 'center', overflow: 'hidden', padding: 12 },
  wall: { position: 'absolute', top: 6, left: 6, right: 6, fontSize: 24, lineHeight: 44, opacity: 0.22 },
  hat: { fontSize: 38, lineHeight: 44, marginBottom: -20, zIndex: 1 },
  neck: { fontSize: 28, lineHeight: 34, marginTop: -16 },
  floor: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, justifyContent: 'center' },
  stars: { fontFamily: font.heavy, fontSize: 21, lineHeight: 28 },
  bar: { height: 12, borderRadius: 6, backgroundColor: color.line, overflow: 'hidden' },
  barFill: { height: 12, borderRadius: 6, backgroundColor: color.gold },
  item: { flexGrow: 1, flexBasis: '46%', backgroundColor: color.surface, borderRadius: 18, padding: 12, alignItems: 'center', gap: 4, ...shadow },
  itemButton: { alignSelf: 'stretch', minHeight: 48, paddingHorizontal: 8 },
  cant: { minHeight: 48, lineHeight: 48 },
});
