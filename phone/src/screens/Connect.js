// The first thing a new phone shows: scan the touch screen's code, say whose phone it is, PIN.

import { CameraView, useCameraPermissions } from 'expo-camera';
import { useRef, useState } from 'react';
import { Image, KeyboardAvoidingView, Linking, Platform, ScrollView, StyleSheet, Text, View } from 'react-native';

import { readAddress, readCode } from '../data/link';
import { Keypad } from '../ui/Keypad';
import { Avatar, Button, Field, Heading, T, Title } from '../ui/parts';
import { useStore } from '../ui/useCalendar';

const DEVICE = Platform.select({ ios: 'iPhone', android: 'Android phone', default: 'Phone' });

export function Connect({ onBack }) {
  const [state, store] = useStore();
  const [step, setStep] = useState('hello'); // hello | scan | type | mine | pin
  const [found, setFound] = useState(null);
  const [error, setError] = useState('');

  const check = async (code) => {
    setError('');
    try {
      setFound(await store.checkCode(code));
      setStep('mine');
    } catch (e) {
      setError(e.message);
      setStep((s) => (s === 'scan' ? 'hello' : s));
    }
  };

  if (step === 'scan') return <Scan onCode={check} onBack={() => setStep('hello')} onType={() => setStep('type')} />;
  if (step === 'type') return <TypeIt onCode={check} error={error} onBack={() => { setError(''); setStep('hello'); }} />;
  if (step === 'mine') {
    return (
      <Page buttons={<>
        <Button label={`Yes, It's ${found.member.name}'s`} kind="primary" onPress={() => setStep('pin')} />
        <Button label="No, Go Back" kind="link" onPress={() => setStep('hello')} />
      </>}>
        <Avatar member={found.member} size={110} />
        <Title style={styles.center}>Is this {found.member.name}'s phone?</Title>
      </Page>
    );
  }
  if (step === 'pin') return <Pin found={found} onDone={(pin) => store.connect(found, pin, DEVICE)} onBack={() => setStep('hello')} />;

  return (
    <Page buttons={<>
      <Button label="Scan Code" kind="primary" onPress={() => { setError(''); setStep('scan'); }} />
      <Button label="Type It Instead" kind="link" onPress={() => { setError(''); setStep('type'); }} />
      {onBack ? <Button label="Not Now" kind="link" onPress={onBack} /> : null}
    </>}>
      <Image source={require('../../assets/splash-icon.png')} style={styles.logo} accessible={false} />
      <Title style={styles.center}>{state.erased ? 'This Phone Was Disconnected' : 'Family Calendar'}</Title>
      <T style={styles.center}>
        {state.erased ? "The family's info has been erased from it. You can connect it again on the touch screen."
          : 'On the touch screen, a parent opens Parents, then App, then Phones, and taps Connect a Phone.'}
      </T>
      {error ? <T kind="error" accessibilityRole="alert" style={styles.center}>{error}</T> : null}
    </Page>
  );
}

function Page({ children, buttons }) {
  return (
    <ScrollView contentContainerStyle={styles.page}>
      <View style={styles.middle}>{children}</View>
      <View style={{ gap: 8 }}>{buttons}</View>
    </ScrollView>
  );
}

function Scan({ onCode, onBack, onType }) {
  const [permission, ask] = useCameraPermissions();
  const [wrong, setWrong] = useState(false);
  const seen = useRef(false); // the camera reports the same code many times a second

  if (!permission) return <View />;
  if (!permission.granted) {
    return (
      <Page buttons={<>
        {permission.canAskAgain ? <Button label="Continue" kind="primary" onPress={ask} />
          : <Button label="Open Settings" kind="primary" onPress={() => Linking.openSettings()} />}
        <Button label="Type It Instead" kind="link" onPress={onType} />
        <Button label="Go Back" kind="link" onPress={onBack} />
      </>}>
        <Text style={{ fontSize: 56 }}>📷</Text>
        <Title style={styles.center}>The Camera Scans the Code</Title>
        <T style={styles.center}>
          {permission.canAskAgain ? "It's only used here, and no pictures are kept." : 'Turn on the camera for this app in Settings, or type the number instead.'}
        </T>
      </Page>
    );
  }
  return (
    <View style={{ flex: 1, padding: 20, gap: 14 }}>
      <Heading style={styles.center}>Point it at the touch screen</Heading>
      <CameraView
        style={styles.camera} facing="back" barcodeScannerSettings={{ barcodeTypes: ['qr'] }}
        onBarcodeScanned={({ data }) => {
          if (seen.current) return;
          const code = readCode(data);
          if (!code) { setWrong(true); return; }
          seen.current = true;
          onCode(code);
        }}
      />
      <T style={styles.center} accessibilityLiveRegion="polite">{wrong ? "That's a different code. Look for the one under Connect a Phone." : ' '}</T>
      <Button label="Type It Instead" kind="link" onPress={onType} />
      <Button label="Go Back" kind="link" onPress={onBack} />
    </View>
  );
}

function TypeIt({ onCode, onBack, error }) {
  const [address, setAddress] = useState('');
  const [number, setNumber] = useState('');
  const [busy, setBusy] = useState(false);
  const url = readAddress(address);
  const ready = url && number.replace(/\D/g, '').length === 6;
  const go = async () => {
    setBusy(true);
    await onCode({ urls: [url], number });
    setBusy(false);
  };
  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={[styles.page, { gap: 18 }]} keyboardShouldPersistTaps="handled">
        <Title>Type What the Touch Screen Shows</Title>
        <Field label="Address" value={address} onChangeText={setAddress} placeholder="192.168.1.20:8000" autoCapitalize="none" autoCorrect={false}
          keyboardType={Platform.OS === 'ios' ? 'numbers-and-punctuation' : 'default'} />
        <Field label="Number" value={number} onChangeText={setNumber} placeholder="482 917" keyboardType="number-pad" maxLength={7} error={error} />
        <Button label={busy ? 'Looking…' : 'Next'} kind="primary" disabled={!ready || busy} onPress={go} />
        <Button label="Go Back" kind="link" onPress={onBack} />
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

function Pin({ found, onDone, onBack }) {
  const { member, need } = found;
  const words = {
    passcode: ['Type your parent passcode', 'The same one you use on the touch screen. Then tap ✓.'],
    pin: ['Type your PIN', 'The one you picked before. A parent can clear it if you forgot.'],
    new_pin: ['Pick a 4-digit PIN', "You'll only need it to switch people."],
  }[need];
  return (
    <ScrollView contentContainerStyle={[styles.page, { alignItems: 'center', gap: 10 }]}>
      <Avatar member={member} size={76} />
      <Heading style={styles.center}>{words[0]}</Heading>
      <T style={styles.center}>{words[1]}</T>
      <Keypad max={need === 'passcode' ? 8 : 4} onDone={onDone} />
      <Button label="Start Over" kind="link" onPress={onBack} />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  page: { flexGrow: 1, padding: 24 },
  middle: { flexGrow: 1, alignItems: 'center', justifyContent: 'center', gap: 16, paddingVertical: 24 },
  center: { textAlign: 'center' },
  logo: { width: 104, height: 104 },
  camera: { flex: 1, borderRadius: 24, overflow: 'hidden' },
});
