// How screens get at the store: const { data, today, store } = useCalendar()

import { createContext, useContext, useEffect, useState, useSyncExternalStore } from 'react';

import { nowIn } from '../data/dates';

const StoreContext = createContext(null);
export const StoreProvider = StoreContext.Provider;

export function useStore() {
  const store = useContext(StoreContext);
  return [useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot), store];
}

export function useCalendar() {
  const [state, store] = useStore();
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => tick((n) => n + 1), 30000); // so "today" moves on at midnight
    return () => clearInterval(timer);
  }, []);
  const { data } = state;
  const { day, time } = nowIn(data.household.timezone);
  return { ...state, store, today: day, time, me: data.members.find((m) => m.id === data.me) };
}
