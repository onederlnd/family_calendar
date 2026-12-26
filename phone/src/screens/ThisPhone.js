// Syncing, switching people, and disconnecting. Also "who's using this phone?" by itself.

import { useState } from 'react';
import { ScrollView, View } from 'react-native';

import { ago } from '../data/dates';
import { Keypad } from '../ui/Keypad';
import { Ask, Avatar, Button, Card, Heading, Hint, Row, T, Title } from '../ui/parts';
import { useCalendar } from '../ui/useCalendar';

export function ThisPhone({ onClose, onReconnect }) {
  const { data, me, store, sync, waiting, syncedAt, unknown } = useCalendar();
  const [ask, setAsk] = useState(null);
  const [switching, setSwitching] = useState(null);
  const others = data.members.filter((m) => m.id !== data.me);

  if (switching) return <SwitchTo member={switching} onBack={() => setSwitching(null)} onDone={onClose} store={store} />;
  const leave = () => setAsk({
    title: 'Disconnect This Phone?',
    text: `The family's info is erased from this phone. It stays on the touch screen.${waiting ? ` ${waiting === 1 ? "1 change that hasn't" : `${waiting} changes that haven't`} synced will be lost.` : ''}`,
    choices: [{ label: 'Disconnect and Erase', kind: 'danger', onPress: () => store.forgetThisPhone() }],
  });
  return (
    <ScrollView contentContainerStyle={{ gap: 14, padding: 18 }}>
      <Title>This Phone</Title>
      <Card style={{ gap: 6 }}>
        <Heading>{sync === 'syncing' ? 'Syncing…' : `Synced ${ago(syncedAt)}`}</Heading>
        <T>{waiting ? `${waiting} change${waiting === 1 ? '' : 's'} waiting. ` : 'Everything is up to date. '}{sync === 'away' ? "This phone can't reach the touch screen right now. It syncs when you open the app on your home Wi-Fi." : ''}</T>
        {unknown ? <Button label="Connect Again" kind="primary" onPress={onReconnect} /> : <Button label="Sync Now" onPress={() => store.sync()} disabled={sync === 'syncing'} />}
      </Card>
      <Card>
        <Heading>Switch People</Heading>
        <Hint style={{ marginBottom: 4 }}>{me ? `${me.name} is using this phone. ` : ''}Switching needs a PIN and your home Wi-Fi.</Hint>
        {others.map((m, i) => (
          <Row key={m.id} first={!i} onPress={() => setSwitching(m)} label={`Switch to ${m.name}`}>
            <Avatar member={m} size={40} /><T kind="strong" style={{ flex: 1 }}>{m.name}</T><Hint style={{ fontSize: 24 }}>›</Hint>
          </Row>
        ))}
      </Card>
      <Button label="Disconnect This Phone" kind="danger" onPress={leave} />
      {me ? <Button label="Close" kind="link" onPress={onClose} /> : null}
      <Ask ask={ask} onClose={() => setAsk(null)} />
    </ScrollView>
  );
}

function SwitchTo({ member, onBack, onDone, store }) {
  return (
    <ScrollView contentContainerStyle={{ gap: 12, padding: 24, alignItems: 'center' }}>
      <Avatar member={member} size={76} />
      <Heading>Hi, {member.name}</Heading>
      {member.can_switch ? (
        <>
          <T style={{ textAlign: 'center' }}>{member.parent ? 'Type your parent passcode, then ✓.' : 'Type your PIN.'}</T>
          <Keypad key={member.id} max={member.parent ? 8 : 4} onDone={async (pin) => { await store.switchTo(member.id, pin); onDone(); }} />
        </>
      ) : <T style={{ textAlign: 'center' }}>{member.name} doesn't have a PIN yet. A parent can set one on the touch screen, under Parents, then Family.</T>}
      <Button label="Go Back" kind="link" onPress={onBack} />
    </ScrollView>
  );
}

// After a parent clears a forgotten PIN.
export function NewPin({ onClose }) {
  const { me, store } = useCalendar();
  return (
    <View style={{ gap: 12, padding: 24, alignItems: 'center' }}>
      <Avatar member={me} size={76} />
      <Heading>Pick a New PIN</Heading>
      <T style={{ textAlign: 'center' }}>4 digits. You'll only need it to switch people.</T>
      <Keypad onDone={async (pin) => { await store.pickPin(pin); onClose(); }} />
      <Button label="Later" kind="link" onPress={onClose} />
    </View>
  );
}
