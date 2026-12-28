// The Family Calendar phone app. It keeps a copy of the family's touch screen, works away from
// home, and swaps changes with the touch screen over the home Wi-Fi.

import { Nunito_600SemiBold } from '@expo-google-fonts/nunito/600SemiBold';
import { Nunito_700Bold } from '@expo-google-fonts/nunito/700Bold';
import { Nunito_800ExtraBold } from '@expo-google-fonts/nunito/800ExtraBold';
import { useFonts } from 'expo-font';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useRef, useState } from 'react';
import { AppState, BackHandler, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';

import { createStore } from './src/createStore';
import { ago } from './src/data/dates';
import { Calendar } from './src/screens/Calendar';
import { Connect } from './src/screens/Connect';
import { EventForm, EventView } from './src/screens/EventPages';
import { Family } from './src/screens/Family';
import { Lists } from './src/screens/Lists';
import { MyPage } from './src/screens/MyPage';
import { Pet } from './src/screens/Pet';
import { NewPin, ThisPhone } from './src/screens/ThisPhone';
import { Avatar, Button, Card, Sheet, T } from './src/ui/parts';
import { CatchProblems, Starting } from './src/ui/Starting';
import { color, font } from './src/ui/theme';
import { StoreProvider, useCalendar, useStore } from './src/ui/useCalendar';

SplashScreen.preventAutoHideAsync().catch(() => {});
const store = createStore();
const SYNC_EVERY = 30000; // while the app is open
const FONT_WAIT = 4000; // then it opens with the phone's own font

export default function App() {
  const [fonts, fontError] = useFonts({ Nunito_600SemiBold, Nunito_700Bold, Nunito_800ExtraBold });
  const [waited, setWaited] = useState(false);
  useEffect(() => {
    store.load();
    SplashScreen.hideAsync().catch(() => {}); // from here on, there's always something to show
    const timer = setTimeout(() => setWaited(true), FONT_WAIT);
    return () => clearTimeout(timer);
  }, []);
  return (
    <SafeAreaProvider>
      <StoreProvider value={store}>
        <StatusBar style="dark" />
        <CatchProblems>{fonts || fontError || waited ? <Main /> : <Starting />}</CatchProblems>
      </StoreProvider>
    </SafeAreaProvider>
  );
}

function Main() {
  const [state] = useStore();
  const { status } = state;

  // Sync when the app opens, when it comes back to the front, and every so often in between.
  useEffect(() => {
    if (status !== 'ready') return undefined;
    store.sync();
    const timer = setInterval(() => { if (AppState.currentState === 'active') store.sync(); }, SYNC_EVERY);
    const back = AppState.addEventListener('change', (now) => { if (now === 'active') store.sync(); });
    return () => { clearInterval(timer); back.remove(); };
  }, [status]);

  if (status === 'loading') return <Starting />;
  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: color.bg }}>
      {status === 'new' ? <Connect /> : state.data.me && state.data.members.some((m) => m.id === state.data.me) ? <Home /> : <ThisPhone />}
    </SafeAreaView>
  );
}

const TABS = [['me', '🏠', 'My Page'], ['calendar', '📅', 'Calendar'], ['lists', '📝', 'Lists'], ['pet', '🐾', 'Pet'], ['family', '👪', 'Family']];

function Home() {
  const { data, me, notes, sync, waiting, syncedAt, unknown, outdated } = useCalendar();
  const [tab, setTab] = useState('me');
  const [event, setEvent] = useState(null); // the one being looked at
  const [form, setForm] = useState(null); // { event } or { day }
  const [phone, setPhone] = useState(false);
  const [newPin, setNewPin] = useState(false);
  const [reconnect, setReconnect] = useState(false);
  const [pulling, setPulling] = useState(false);
  const scroller = useRef(null);
  const tabs = TABS.filter(([key]) => key !== 'pet' || me.shows_stars);
  const current = tabs.some(([key]) => key === tab) ? tab : 'me';
  const go = (key) => { setTab(key); scroller.current?.scrollTo({ y: 0, animated: false }); };

  // Android's back button goes to My Page before it leaves the app.
  useEffect(() => {
    const back = BackHandler.addEventListener('hardwareBackPress', () => {
      if (current === 'me') return false;
      go('me');
      return true;
    });
    return () => back.remove();
  }, [current]);

  const pull = async () => { setPulling(true); await store.sync(); setPulling(false); };
  const closeReconnect = () => setReconnect(false);
  useEffect(() => { if (!unknown) setReconnect(false); }, [unknown]);

  const line = unknown ? 'Needs connecting again' : sync === 'syncing' && !waiting ? 'Syncing…'
    : waiting ? `${waiting} change${waiting === 1 ? '' : 's'} to sync` : `Synced ${ago(syncedAt)}`;
  return (
    <View style={{ flex: 1 }}>
      <Pressable accessibilityRole="button" accessibilityLabel={`${line}. This phone: syncing and switching people`} onPress={() => setPhone(true)} style={styles.top}>
        <View style={[styles.light, { backgroundColor: unknown || outdated ? color.danger : sync === 'away' ? color.gold : color.accent }]} />
        <T kind="hint" style={{ flex: 1 }}>{line}{sync === 'away' ? ' · away from home' : ''}</T>
        <Avatar member={me} size={36} />
      </Pressable>

      <ScrollView ref={scroller} contentContainerStyle={styles.page} keyboardShouldPersistTaps="handled"
        refreshControl={<RefreshControl refreshing={pulling} onRefresh={pull} tintColor={color.accent} />}>
        {unknown ? (
          <Card style={styles.banner}>
            <T kind="strong">The touch screen doesn't know this phone</T>
            <T>Connect it again to keep syncing. Your changes are safe here.</T>
            <Button label="Connect Again" kind="primary" onPress={() => setReconnect(true)} />
          </Card>
        ) : null}
        {outdated ? <Card style={styles.banner}><T kind="strong">Update this app</T><T>The touch screen has a newer version, so this phone can't show what's new.</T></Card> : null}
        {data.needs_pin ? <Card style={styles.banner}><T kind="strong">You need a new PIN</T><Button label="Pick One" onPress={() => setNewPin(true)} /></Card> : null}
        {notes.length ? (
          <Card style={styles.banner}>
            {notes.map((n) => <T key={n.id}>{n.text}</T>)}
            <Button label="Got It" onPress={() => store.clearNotes()} />
          </Card>
        ) : null}

        {current === 'me' ? <MyPage openEvent={setEvent} openPet={() => go('pet')} openLists={() => go('lists')} /> : null}
        {current === 'calendar' ? <Calendar openEvent={setEvent} newEvent={(day) => setForm({ day })} /> : null}
        {current === 'lists' ? <Lists /> : null}
        {current === 'pet' ? <Pet /> : null}
        {current === 'family' ? <Family openEvent={setEvent} /> : null}
      </ScrollView>

      <View style={styles.tabs} accessibilityRole="tablist">
        {tabs.map(([key, icon, label]) => {
          const on = key === current;
          return (
            <Pressable key={key} accessibilityRole="tab" accessibilityState={{ selected: on }} accessibilityLabel={label} onPress={() => go(key)} style={styles.tab}>
              <View style={[styles.tabIcon, on && { backgroundColor: color.soft }]}><Text allowFontScaling={false} style={{ fontSize: 22, lineHeight: 28 }}>{icon}</Text></View>
              <Text allowFontScaling={false} numberOfLines={1} style={[styles.tabText, on && { color: color.accent, fontFamily: font.heavy }]}>{label}</Text>
              {key === 'me' && data.approvals.length ? <View style={styles.badge}><Text allowFontScaling={false} style={styles.badgeText}>{data.approvals.length}</Text></View> : null}
            </Pressable>
          );
        })}
      </View>

      <Sheet open={!!event} onClose={() => setEvent(null)}>
        {event ? <EventView event={event} onClose={() => setEvent(null)} onEdit={() => { setForm({ event }); setEvent(null); }} /> : null}
      </Sheet>
      <Sheet full open={!!form} onClose={() => setForm(null)}>
        {form ? <EventForm event={form.event} day={form.day} onClose={() => setForm(null)} /> : null}
      </Sheet>
      <Sheet full open={phone} onClose={() => setPhone(false)}>
        <ThisPhone onClose={() => setPhone(false)} onReconnect={() => { setPhone(false); setReconnect(true); }} />
      </Sheet>
      <Sheet full open={newPin} onClose={() => setNewPin(false)}><NewPin onClose={() => setNewPin(false)} /></Sheet>
      <Sheet full open={reconnect} onClose={closeReconnect}><Connect onBack={closeReconnect} /></Sheet>
    </View>
  );
}

const styles = StyleSheet.create({
  top: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 18, minHeight: 52 },
  light: { width: 10, height: 10, borderRadius: 5 },
  page: { padding: 18, paddingTop: 6, paddingBottom: 28, gap: 14 },
  banner: { backgroundColor: color.warn, gap: 10 },
  tabs: { flexDirection: 'row', backgroundColor: color.surface, borderTopWidth: 1, borderTopColor: color.line, paddingTop: 6, paddingBottom: 4 },
  tab: { flex: 1, alignItems: 'center', minHeight: 54 },
  tabIcon: { borderRadius: 16, paddingHorizontal: 14, paddingVertical: 1 },
  tabText: { fontFamily: font.bold, fontSize: 13, color: color.muted, marginTop: 1 },
  badge: { position: 'absolute', top: -2, right: '22%', minWidth: 20, height: 20, borderRadius: 10, backgroundColor: color.danger, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 5 },
  badgeText: { color: '#fff', fontFamily: font.heavy, fontSize: 12, lineHeight: 16 },
});
