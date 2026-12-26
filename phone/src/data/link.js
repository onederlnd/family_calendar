// Reading what the touch screen shows for connecting a phone.

// The QR code: "familycalendar://connect?k=<secret>&u=<address>&u=<another address>"
export function readCode(text) {
  const start = 'familycalendar://connect?';
  if (!text || !text.startsWith(start)) return null;
  let secret = '';
  const urls = [];
  for (const pair of text.slice(start.length).split('&')) {
    const at = pair.indexOf('=');
    const key = pair.slice(0, at);
    let value;
    try {
      value = decodeURIComponent(pair.slice(at + 1).replace(/\+/g, ' '));
    } catch {
      return null;
    }
    if (key === 'k') secret = value;
    if (key === 'u' && /^https?:\/\/[^/]+$/.test(value)) urls.push(value);
  }
  return secret && urls.length ? { secret, urls } : null;
}

// An address someone typed: "192.168.1.20:8000". The port is 8000 if they left it off.
export function readAddress(text) {
  const typed = text.trim().toLowerCase().replace(/^http:\/\//, '').replace(/\/+$/, '');
  const match = /^([a-z0-9.-]+)(?::(\d{2,5}))?$/.exec(typed);
  return match ? `http://${match[1]}:${match[2] || 8000}` : null;
}
