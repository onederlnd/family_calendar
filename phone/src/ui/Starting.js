// What shows before the app is ready, or if it breaks: never just a blank screen.
// It uses the phone's own font, because ours may be what's still loading.

import { Component, useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { color } from './theme';

export function Starting() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), 6000);
    return () => clearTimeout(timer);
  }, []);
  return (
    <View style={styles.page}>
      <Text style={styles.title}>Family Calendar</Text>
      <Text style={styles.text}>{slow ? 'This is taking a while. Try closing the app and opening it again.' : 'Getting ready…'}</Text>
    </View>
  );
}

export class CatchProblems extends Component {
  state = { problem: null };

  static getDerivedStateFromError(problem) {
    return { problem };
  }

  render() {
    const { problem } = this.state;
    if (!problem) return this.props.children;
    return (
      <View style={styles.page}>
        <Text style={styles.title}>Something Went Wrong</Text>
        <Text style={styles.text}>Your calendar is still saved on this phone.</Text>
        <Text selectable style={styles.text}>{String(problem?.message || problem)}</Text>
        <Pressable accessibilityRole="button" onPress={() => this.setState({ problem: null })} style={styles.button}>
          <Text style={styles.buttonText}>Try Again</Text>
        </Pressable>
      </View>
    );
  }
}

const styles = StyleSheet.create({
  page: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 14, padding: 28, backgroundColor: color.bg },
  title: { fontSize: 26, fontWeight: '800', color: color.ink, textAlign: 'center' },
  text: { fontSize: 17, lineHeight: 24, color: color.ink, textAlign: 'center' },
  button: { minHeight: 52, borderRadius: 26, paddingHorizontal: 28, justifyContent: 'center', backgroundColor: color.accent },
  buttonText: { fontSize: 18, fontWeight: '800', color: '#fff' },
});
