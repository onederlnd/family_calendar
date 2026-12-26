// The store, hooked up to the real phone: its storage, its secure storage and its Wi-Fi.

import AsyncStorage from '@react-native-async-storage/async-storage';
import { randomUUID } from 'expo-crypto';
import * as SecureStore from 'expo-secure-store';

import { Store } from './data/store';

const TOKEN = 'family-calendar-token';
// Only on this phone, and only while it's unlocked: not copied to a new phone from a backup.
const OPTIONS = { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY };

export const createStore = () => new Store({
  storage: AsyncStorage,
  secure: {
    get: () => SecureStore.getItemAsync(TOKEN, OPTIONS),
    set: (token) => SecureStore.setItemAsync(TOKEN, token, OPTIONS),
    remove: () => SecureStore.deleteItemAsync(TOKEN, OPTIONS),
  },
  fetch: (url, options) => fetch(url, options),
  uuid: randomUUID,
});
