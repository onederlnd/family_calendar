// Talking to the touch screen over the home Wi-Fi.

export class Unreachable extends Error {} // not at home, or the touch screen is off
export class Refused extends Error { // it answered, and said no
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function call(fetch, url, path, { body, token, wait = 20000 } = {}) {
  const giveUp = new AbortController();
  const timer = setTimeout(() => giveUp.abort(), wait);
  let response, text;
  try {
    response = await fetch(`${url}/api/phone/${path}`, {
      method: body ? 'POST' : 'GET',
      headers: {
        Accept: 'application/json',
        ...(body && { 'Content-Type': 'application/json' }),
        ...(token && { Authorization: `Bearer ${token}` }),
      },
      body: body && JSON.stringify(body),
      signal: giveUp.signal,
    });
    text = await response.text();
  } catch {
    throw new Unreachable("Can't reach the touch screen.");
  } finally {
    clearTimeout(timer);
  }
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Unreachable("That isn't a Family Calendar."); // some other Wi-Fi's sign-in page, say
  }
  if (response.ok) return data;
  const why = data?.detail;
  throw new Refused(response.status, why?.code || '', why?.message || 'That didn\'t work. Please try again.');
}

// Which of these addresses is our calendar? Asks them all at once and takes the first that is.
// Another family's calendar can have the same address on their Wi-Fi, so its id has to match
// before this phone sends its token there. (With no id yet, while connecting, any will do.)
export async function findCalendar(fetch, urls, calendar) {
  const ask = async (url) => {
    const hello = await call(fetch, url, 'hello', { wait: 4000 });
    if (hello.app !== 'family-calendar' || (calendar && hello.calendar !== calendar)) throw new Unreachable();
    return url;
  };
  // The first yes wins; it's a no only once every address has said no.
  const found = await new Promise((done) => {
    let left = urls.length;
    if (!left) done(null);
    urls.forEach((url) => ask(url).then(done, () => { left -= 1; if (!left) done(null); }));
  });
  if (!found) {
    throw new Unreachable("Can't find the touch screen. Is this phone on your home Wi-Fi?");
  }
  return found;
}
