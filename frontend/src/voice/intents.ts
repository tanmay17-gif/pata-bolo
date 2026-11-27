// Voice intents: multilingual token lists

export const INTENTS = {
  yes: [
    'haan', 'ha', 'ji', 'sahi', 'theek', 'thik', 'yes', 'ok', 'okay', 'haan ji', 'bilkul',
    'हाँ', 'हा', 'जी', 'सही', 'ठीक', 'ஆமா', 'ஆம்', 'सரி', 'होय', 'हो', 'बरोबर',
  ],
  no: [
    'nahi', 'nahin', 'galat', 'no', 'nope', 'wrong',
    'नहीं', 'गलत', 'இல்லை', 'தவறு', 'नको', 'चूक',
  ],
  pick: {
    1: ['ek', 'one', 'pehla', 'first', '1', 'एक', 'पहला', 'ஒன்று', 'मुதல்', 'पहिला'],
    2: ['do', 'two', 'doosra', 'dusra', 'second', '2', 'दो', 'दूसरा', 'இரண்டு', 'दोन', 'दुसरा'],
    3: ['teen', 'three', 'teesra', 'tisra', 'third', '3', 'तीन', 'तीसरा', 'மூன்று'],
  },
  emergency: ['madad', 'help', 'emergency', 'bachao', 'बचाओ', 'मदद', 'सहायता', 'உதவி', 'अवसर'],
  driverShare: ['driver ko bhejo', 'driver bhejo', 'share karo', 'send driver', 'ड्राइवर को भेजो'],
  repeat: ['phir se', 'dobara', 'again', 'repeat', 'दोबारा', 'फिर से'],
  driverRepeat: ['phir se bolo', 'aur landmark', 'doosra raasta', 'rephrase', 'फिर से बोलो', 'மீண்டும் சொல்'],
  distance: ['kitna door', 'how far', 'distance', 'kitni door', 'कितना दूर', 'எவ்வளவு தூரம்'],
  pause: ['ruko', 'wait', 'pause', 'thahro', 'रुको', 'थांब', 'நில்'],
};

export type IntentKey = 'yes' | 'no' | 'emergency' | 'driverShare' | 'repeat' | 'driverRepeat' | 'distance' | 'pause';

function normalise(text: string): string {
  return text.normalize('NFKC').toLowerCase().trim();
}

function matchesToken(t: string, token: string): boolean {
  const n = normalise(token);
  if (t === n) return true;
  if (t.startsWith(n + ' ') || t.endsWith(' ' + n) || t.includes(' ' + n + ' ')) return true;
  return false;
}

export function detectIntent(transcript: string): IntentKey | number | null {
  const t = normalise(transcript);
  if (!t) return null;

  for (const word of INTENTS.emergency) {
    if (t.includes(normalise(word))) return 'emergency';
  }
  for (const word of INTENTS.driverShare) {
    if (t.includes(normalise(word))) return 'driverShare';
  }
  for (const word of INTENTS.driverRepeat) {
    if (t.includes(normalise(word))) return 'driverRepeat';
  }
  for (const word of INTENTS.pause) {
    if (matchesToken(t, word)) return 'pause';
  }
  for (const word of INTENTS.distance) {
    if (t.includes(normalise(word))) return 'distance';
  }
  for (const word of INTENTS.repeat) {
    if (t.includes(normalise(word))) return 'repeat';
  }
  for (const word of INTENTS.no) {
    if (matchesToken(t, word)) return 'no';
  }
  for (const word of INTENTS.yes) {
    if (matchesToken(t, word)) return 'yes';
  }
  for (const [num, words] of Object.entries(INTENTS.pick)) {
    for (const word of words) {
      if (matchesToken(t, word)) return parseInt(num, 10);
    }
  }
  return null;
}
