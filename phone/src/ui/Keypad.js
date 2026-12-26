// The number pad for PINs and passcodes.

import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { T } from './parts';
import { color, font, shadow } from './theme';

// onDone gets the digits and may take a while (the touch screen checks them). If it fails, its
// message shows and the digits clear for another try.
export function Keypad({ max = 4, onDone }) {
  const [digits, setDigits] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const done = async (code) => {
    setBusy(true);
    try {
      await onDone(code);
    } catch (e) {
      setError(e.message);
      setDigits('');
    }
    setBusy(false);
  };
  const press = (digit) => {
    if (digits.length >= max) return;
    setError('');
    const next = digits + digit;
    setDigits(next);
    if (max === 4 && next.length === 4) done(next); // a PIN is always four, so no need for ✓
  };

  return (
    <View style={{ alignItems: 'center', gap: 10 }}>
      <View style={styles.dots} accessible accessibilityLabel={`${digits.length} digits typed`}>
        {Array.from({ length: Math.max(4, digits.length) }, (_, i) => <View key={i} style={[styles.dot, i < digits.length && styles.dotOn]} />)}
      </View>
      <T kind="error" accessibilityRole="alert" style={styles.error}>{busy ? ' ' : error || ' '}</T>
      <View style={styles.keys}>
        {[1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => <Key key={n} label={String(n)} onPress={() => press(String(n))} disabled={busy} />)}
        <Key label="⌫" name="Delete" onPress={() => setDigits(digits.slice(0, -1))} disabled={busy} />
        <Key label="0" onPress={() => press('0')} disabled={busy} />
        {max > 4 ? <Key label="✓" name="Done" go onPress={() => done(digits)} disabled={busy || digits.length < 4} /> : <View style={styles.space} />}
      </View>
    </View>
  );
}

function Key({ label, name, go, disabled, onPress }) {
  return (
    <Pressable
      accessibilityRole="button" accessibilityLabel={name || label} disabled={disabled} onPress={onPress}
      style={({ pressed }) => [styles.key, go && { backgroundColor: color.accent }, pressed && { backgroundColor: color.soft }, disabled && { opacity: 0.5 }]}
    >
      <Text allowFontScaling={false} style={[styles.keyText, go && { color: '#fff' }]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  dots: { flexDirection: 'row', gap: 14, height: 20 },
  dot: { width: 18, height: 18, borderRadius: 9, borderWidth: 2, borderColor: color.accent },
  dotOn: { backgroundColor: color.accent },
  error: { textAlign: 'center', minHeight: 24 },
  keys: { flexDirection: 'row', flexWrap: 'wrap', width: 252, gap: 14, justifyContent: 'center' },
  key: { width: 74, height: 74, borderRadius: 37, backgroundColor: color.surface, alignItems: 'center', justifyContent: 'center', ...shadow },
  space: { width: 74, height: 74 },
  keyText: { fontFamily: font.bold, fontSize: 28, color: color.ink },
});
