// Voice intents: multilingual token lists

export const INTENTS = {
  yes: ['haan', 'ha', 'ji', 'sahi', 'theek', 'yes', 'ok', 'haan ji', 'bilkul',
        'हाँ', 'सही', 'ठीक', 'ஆமா', 'ஆம்', 'होय', 'हो'],
  no: ['nahi', 'nahin', 'galat', 'no', 'nope', 'गलत', 'नहीं', 'இல்லை', 'नको', 'chukk', 'chukkhu'],
  pick: {
    1: ['ek', 'one', 'pehla', 'first', 'एक', 'ஒன்று', 'एक', 'pahla'],
    2: ['do', 'two', 'doosra', 'second', 'दो', 'இரண்டு', 'दोन', 'dusra'],
    3: ['teen', 'three', 'teesra', 'third', 'तीन', 'மூன்று', 'तीन'],
  },
  emergency: ['madad', 'help', 'emergency', 'bachao', 'बचाओ', 'मदद', 'emergency', 'bachao'],
  driverShare: ['driver ko bhejo', 'driver bhejo', 'share karo', 'send driver'],
  repeat: ['phir se', 'dobara', 'again', 'repeat', 'दोबारा'],
  driverRepeat: ['phir se bolo', 'aur landmark', 'doosra raasta', 'rephrase'],
  distance: ['kitna door', 'how far', 'distance', 'kitni door'],
  pause: ['ruko', 'wait', 'pause', 'thaho', 'रुको'],
};

export type IntentKey = keyof typeof INTENTS;

function normalise(text: string): string {
  return text.toLowerCase().trim();
}

export function detectIntent(transcript: string): IntentKey | number | null {
  const t = normalise(transcript);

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
    if (t.includes(normalise(word))) return 'pause';
  }
  for (const word of INTENTS.distance) {
    if (t.includes(normalise(word))) return 'distance';
  }
  for (const word of INTENTS.repeat) {
    if (t.includes(normalise(word))) return 'repeat';
  }
  for (const word of INTENTS.yes) {
    if (t === normalise(word) || t.startsWith(normalise(word) + ' ')) return 'yes';
  }
  for (const word of INTENTS.no) {
    if (t === normalise(word) || t.startsWith(normalise(word) + ' ')) return 'no';
  }
  // Pick number
  for (const [num, words] of Object.entries(INTENTS.pick)) {
    for (const word of words) {
      if (t === normalise(word) || t.startsWith(normalise(word) + ' ')) return parseInt(num);
    }
  }
  return null;
}
