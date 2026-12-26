// The pieces every screen is built from.

import { Modal, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { color, font, shadow, tint } from './theme';

export function T({ kind = 'body', style, ...rest }) {
  return <Text style={[styles.text, styles[kind], style]} {...rest} />;
}

export const Title = (props) => <T kind="title" accessibilityRole="header" {...props} />;
export const Heading = (props) => <T kind="heading" accessibilityRole="header" {...props} />;
export const Hint = (props) => <T kind="hint" {...props} />;

export function Card({ style, ...rest }) {
  return <View style={[styles.card, style]} {...rest} />;
}

export function Button({ label, onPress, kind = 'plain', disabled, style }) {
  return (
    <Pressable
      accessibilityRole="button" accessibilityState={{ disabled: !!disabled }} disabled={disabled} onPress={onPress}
      style={({ pressed }) => [styles.button, styles[`button_${kind}`], pressed && styles.pressed, disabled && styles.off, style]}
    >
      <T style={[styles.buttonText, kind === 'primary' && { color: '#fff' }, kind === 'danger' && { color: color.danger },
        kind === 'link' && { color: color.accent }]}>{label}</T>
    </Pressable>
  );
}

// Someone's picture (or first letter) in a circle of their color, like on the touch screen.
export function Avatar({ member, size = 44 }) {
  const letter = !member.picture;
  return (
    <View
      accessible={false}
      style={{ width: size, height: size, borderRadius: size / 2, alignItems: 'center', justifyContent: 'center',
        backgroundColor: letter ? member.color : tint(member.color, 0.28) }}
    >
      <Text allowFontScaling={false} style={{ fontSize: size * (letter ? 0.46 : 0.54), color: '#fff', fontFamily: letter ? font.heavy : undefined }}>
        {member.badge}
      </Text>
    </View>
  );
}

export function Row({ children, onPress, first, label, style }) {
  const look = [styles.row, !first && styles.rowLine, style];
  if (!onPress) return <View style={look}>{children}</View>;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress} style={({ pressed }) => [...look, pressed && styles.pressed]}>
      {children}
    </Pressable>
  );
}

// A round tick, with its words. "waiting" is done but not approved by a parent yet.
export function Tick({ done, waiting, title, sub, picture, onPress, first, disabled }) {
  return (
    <Pressable
      accessibilityRole="checkbox" accessibilityState={{ checked: !!done, disabled: !!disabled }} disabled={disabled} onPress={onPress}
      accessibilityLabel={sub ? `${title}, ${sub}` : title}
      style={({ pressed }) => [styles.row, !first && styles.rowLine, pressed && styles.pressed]}
    >
      <View style={[styles.tick, done && styles.tickOn, waiting && styles.tickWaiting]}>
        {done ? <Text allowFontScaling={false} style={styles.tickMark}>✓</Text> : null}
      </View>
      {picture ? <Text style={styles.picture}>{picture}</Text> : null}
      <View style={{ flex: 1 }}>
        <T kind="strong" style={done && styles.doneText}>{title}</T>
        {sub ? <Hint>{sub}</Hint> : null}
      </View>
    </Pressable>
  );
}

export function Chip({ label, on, onPress, tone = color.accent, children }) {
  return (
    <Pressable
      accessibilityRole="button" accessibilityState={{ selected: !!on }} accessibilityLabel={label} onPress={onPress}
      style={({ pressed }) => [styles.chip, on && { borderColor: tone, backgroundColor: tint(tone, 0.14) }, pressed && styles.pressed]}
    >
      {children}
      <T style={{ fontFamily: font.bold }}>{label}</T>
    </Pressable>
  );
}

export function Field({ label, error, style, ...rest }) {
  return (
    <View style={{ gap: 6 }}>
      {label ? <T kind="strong">{label}</T> : null}
      <TextInput accessibilityLabel={label} placeholderTextColor={color.muted} style={[styles.input, style]} {...rest} />
      {error ? <T kind="error" accessibilityRole="alert">{error}</T> : null}
    </View>
  );
}

// A card that slides up over the screen: questions, and pages like the event form.
export function Sheet({ open, onClose, children, full }) {
  return (
    <Modal visible={open} transparent={!full} animationType="slide" onRequestClose={onClose}>
      {full ? <SafeAreaView style={{ flex: 1, backgroundColor: color.bg }}>{children}</SafeAreaView> : (
        <View style={styles.backdrop}>
          <Pressable style={{ flex: 1 }} accessibilityLabel="Close" onPress={onClose} />
          <SafeAreaView edges={['bottom']} style={styles.sheet}>{children}</SafeAreaView>
        </View>
      )}
    </Modal>
  );
}

// "Delete this?" with a big yes and no.
export function Ask({ ask, onClose }) {
  return (
    <Sheet open={!!ask} onClose={onClose}>
      <Heading>{ask?.title}</Heading>
      {ask?.text ? <T>{ask.text}</T> : null}
      {ask?.choices.map((c) => (
        <Button key={c.label} label={c.label} kind={c.kind} onPress={() => { onClose(); c.onPress(); }} />
      ))}
      <Button label="Cancel" kind="link" onPress={onClose} />
    </Sheet>
  );
}

export function PageHead({ title, onBack, right }) {
  return (
    <View style={styles.pageHead}>
      <Button label="Cancel" kind="link" onPress={onBack} style={styles.headButton} />
      <T kind="heading" accessibilityRole="header" numberOfLines={1} style={{ flex: 1, textAlign: 'center' }}>{title}</T>
      {right || <View style={{ width: 72 }} />}
    </View>
  );
}

const styles = StyleSheet.create({
  text: { fontFamily: font.regular, fontSize: 17, color: color.ink, lineHeight: 23 },
  body: {},
  strong: { fontFamily: font.bold },
  title: { fontFamily: font.heavy, fontSize: 28, lineHeight: 34 },
  heading: { fontFamily: font.heavy, fontSize: 20, lineHeight: 26 },
  hint: { fontSize: 15, lineHeight: 20, color: color.muted },
  error: { fontSize: 15, lineHeight: 20, color: color.danger },
  card: { backgroundColor: color.surface, borderRadius: 20, paddingHorizontal: 16, paddingVertical: 12, ...shadow },
  button: { minHeight: 52, borderRadius: 26, paddingHorizontal: 20, paddingVertical: 10, alignItems: 'center', justifyContent: 'center' },
  button_plain: { backgroundColor: color.surface, ...shadow },
  button_primary: { backgroundColor: color.accent, ...shadow },
  button_danger: { backgroundColor: color.surface, ...shadow },
  button_link: { backgroundColor: 'transparent' },
  buttonText: { fontFamily: font.heavy, fontSize: 18, textAlign: 'center' },
  pressed: { opacity: 0.6 },
  off: { opacity: 0.45 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 58, paddingVertical: 8 },
  rowLine: { borderTopWidth: 1, borderTopColor: color.line },
  tick: { width: 34, height: 34, borderRadius: 17, borderWidth: 2.5, borderColor: color.accent, alignItems: 'center', justifyContent: 'center' },
  tickOn: { backgroundColor: color.accent },
  tickWaiting: { backgroundColor: color.gold, borderColor: color.gold },
  tickMark: { color: '#fff', fontSize: 18, fontFamily: font.heavy, lineHeight: 22 },
  picture: { fontSize: 24 },
  doneText: { color: color.muted },
  chip: { minHeight: 48, borderRadius: 24, borderWidth: 2, borderColor: color.line, backgroundColor: color.surface, paddingHorizontal: 14, flexDirection: 'row', alignItems: 'center', gap: 8 },
  input: { minHeight: 52, borderRadius: 14, borderWidth: 2, borderColor: color.line, backgroundColor: color.surface, paddingHorizontal: 14, paddingVertical: 10, fontSize: 17, fontFamily: font.regular, color: color.ink },
  backdrop: { flex: 1, backgroundColor: 'rgba(60, 45, 25, 0.35)' },
  sheet: { backgroundColor: color.bg, borderTopLeftRadius: 28, borderTopRightRadius: 28, padding: 20, gap: 12, maxHeight: '88%' },
  pageHead: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 8, paddingVertical: 6 },
  headButton: { paddingHorizontal: 10, minWidth: 72 },
});
