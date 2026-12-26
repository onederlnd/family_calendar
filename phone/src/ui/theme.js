// The touch screen's colors and font (app/static/css/base.css), so the phone looks like family.

export const color = {
  bg: '#fbf7f0', surface: '#ffffff', ink: '#3a3329', muted: '#6f6558', line: '#efe6d8',
  accent: '#2f6f5e', soft: '#e4f0ea', danger: '#b42318', warn: '#fff5d6', gold: '#e8a036',
};

export const font = { regular: 'Nunito_600SemiBold', bold: 'Nunito_700Bold', heavy: 'Nunito_800ExtraBold' };

// A pale version of a person's color, for behind their picture and their events.
export function tint(hex, amount = 0.16) {
  const mix = (at) => Math.round(255 - (255 - parseInt(hex.slice(at, at + 2), 16)) * amount);
  return `rgb(${mix(1)}, ${mix(3)}, ${mix(5)})`;
}

export const shadow = { boxShadow: '0px 2px 10px rgba(90, 70, 40, 0.09)' };
