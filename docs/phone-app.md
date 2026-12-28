# The phone app

An iPhone and Android app that connects to the touch screen. Each phone keeps its own copy, so
it works anywhere. It syncs when it's open on the same Wi-Fi as the touch screen. Nothing goes
through a server on the internet.

## Try it

You need [Node.js](https://nodejs.org) 22 or newer, and the free **Expo Go** app on the phone.
The phone and the computer have to be on the same Wi-Fi.

**1. Start the touch screen app** with a pretend family, so your real one isn't touched:

```
FC_DATABASE_URL=sqlite:///data/try.db scripts/dev.sh --lan
```

Open <http://localhost:8000> and set up a family.

**2. Start the phone app** in a second terminal:

```
cd phone
npm install
npx expo start
```

**3. Open it on the phone.** Scan the code in the terminal: with the Camera app on an iPhone,
or inside Expo Go on Android. Say yes when it asks about the local network.

**iPhones only:** Expo makes you sign in first. Make a free account at
[expo.dev/signup](https://expo.dev/signup), run `npx expo login` in the `phone` folder, and sign in to
Expo Go on the iPhone with the same account. Android doesn't need this.

**4. Connect it.** On the touch screen: **Parents → App → Phones → Connect a Phone**. Pick
whose phone it is, then tap **Scan Code** on the phone.

## How it works

- **The touch screen has the main copy.** Phones send what changed and get a fresh copy back.
- **Connecting** uses a code that works once, for 5 minutes. Parents type their passcode. Kids
  pick a 4-digit PIN.
- **The PIN is only for switching people** on a phone, and switching needs the home Wi-Fi.
- **Changes made away from home** show right away on that phone and wait to sync.
- **If two people change the same event**, the newest change wins, and the phone says so.
- **Chores done away from home** wait for a parent's OK, like on the touch screen.
- **Lost a phone?** Parents → App → Phones → the phone → **Disconnect This Phone**. It stops
  syncing right away. Its copy is erased the next time the app opens on your Wi-Fi, so a phone
  that never comes home keeps the last copy it had.

Phones talk to the touch screen over plain http on the home Wi-Fi, like the browser does.

## The code

```
phone/
  App.js          the tabs, and when to sync
  app.json        name, icon and permissions
  src/data/       the phone's copy, waiting changes and syncing (no screens in here)
  src/screens/    one file for each page
  src/ui/         buttons, cards, colors and the number pad
  tests/          npm test (the sync test starts the real touch screen app)
app/phones.py           connecting, PINs and disconnecting
app/phone_snapshot.py   the copy a phone gets
app/phone_ops.py        the changes a phone can send
app/routes/phones.py    the Phones pages and the addresses the app talks to
```

If a change to `phone_snapshot.py` would confuse phones that haven't updated, raise `FORMAT`
there and `COPY_FORMAT` in `phone/src/data/store.js`.

## Not done yet

- Putting it in the App Store and Google Play (developer accounts, a name, store pages).
- A demo for Apple's reviewers, who won't have a touch screen.
- The stores' rules about kids' privacy.
