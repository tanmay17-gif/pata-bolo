// i18n translations for the UI

export type Lang = 'hi' | 'en' | 'mr' | 'ta';

export interface Translations {
  appName: string;
  tagline: string;
  speakAddress: string;
  orType: string;
  listening: string;
  processing: string;
  tapMicToStart: string;
  confirm: string;
  retry: string;
  shareDriver: string;
  emergency: string;
  pinFound: string;
  noPinFound: string;
  whyThisPin: string;
  confidence: string;
  digipin: string;
  copy: string;
  copied: string;
  sendWhatsApp: string;
  samplePhrases: string[];
  confirmQuestion: string;
  teachMode: string;
  teachQuestion: string;
  whisperMode: string;
  holdCloser: string;
  noSpeech: string;
  notAllowed: string;
  networkError: string;
  noTTS: string;
  driverLink: string;
  arrived: string;
  memoryTitle: string;
  memoryEmpty: string;
  exportGeoJSON: string;
  emergencyTitle: string;
  call112: string;
  shareLocation: string;
  disclaimer: string;
  footer: string;
  langLabel: string;
}

const hi: Translations = {
  appName: 'पता बोलो',
  tagline: 'आपकी आवाज़ में आपका पता',
  speakAddress: 'अपना पता बोलें',
  orType: 'या यहाँ टाइप करें',
  listening: 'सुन रहे हैं...',
  processing: 'ढूंढ रहे हैं...',
  tapMicToStart: 'माइक दबाएं और बोलें',
  confirm: 'हाँ, सही है',
  retry: 'फिर से बोलें',
  shareDriver: 'ड्राइवर को भेजें',
  emergency: 'आपातकाल',
  pinFound: 'जगह मिली!',
  noPinFound: 'जगह नहीं मिली',
  whyThisPin: 'यह पिन क्यों?',
  confidence: 'भरोसा',
  digipin: 'DIGIPIN',
  copy: 'कॉपी करें',
  copied: 'कॉपी हो गया!',
  sendWhatsApp: 'WhatsApp पर भेजें',
  samplePhrases: [
    'हरि मिठाई के सामने',
    'नीले मंदिर के पीछे',
    'अस्पताल के पास, दूसरा गेट',
  ],
  confirmQuestion: 'क्या यह सही जगह है?',
  teachMode: 'आपकी GPS की जगह सही है। इसे क्या बुलाएंगे?',
  teachQuestion: 'यहाँ का नाम बताएं',
  whisperMode: 'फुसफुसाहट मोड',
  holdCloser: 'फोन को मुंह के पास रखें',
  noSpeech: 'कुछ सुनाई नहीं दिया। फिर से बोलें।',
  notAllowed: 'माइक की अनुमति नहीं है। ब्राउज़र सेटिंग जांचें।',
  networkError: 'नेटवर्क समस्या। फिर से कोशिश करें।',
  noTTS: 'आवाज़ उपलब्ध नहीं है। नीचे पढ़ें।',
  driverLink: 'ड्राइवर लिंक',
  arrived: 'पहुँच गए!',
  memoryTitle: 'सहेजी गई जगहें',
  memoryEmpty: 'कोई जगह नहीं सहेजी गई।',
  exportGeoJSON: 'GeoJSON एक्सपोर्ट',
  emergencyTitle: 'आपातकाल',
  call112: '112 पर कॉल करें',
  shareLocation: 'स्थान साझा करें',
  disclaimer: 'यह किसी आधिकारिक आपातकालीन सेवा से जुड़ा नहीं है।',
  footer: '© OpenStreetMap योगदानकर्ता • DIGIPIN: इंडिया पोस्ट',
  langLabel: 'भाषा',
};

const en: Translations = {
  appName: 'Pata Bolo',
  tagline: "India's voice address",
  speakAddress: 'Speak your location',
  orType: 'or type below',
  listening: 'Listening...',
  processing: 'Locating...',
  tapMicToStart: 'Tap the mic and speak',
  confirm: 'Yes, correct',
  retry: 'Try again',
  shareDriver: 'Share with driver',
  emergency: 'Emergency',
  pinFound: 'Location found!',
  noPinFound: 'Location not found',
  whyThisPin: 'Why this pin?',
  confidence: 'Confidence',
  digipin: 'DIGIPIN',
  copy: 'Copy',
  copied: 'Copied!',
  sendWhatsApp: 'Send on WhatsApp',
  samplePhrases: [
    'Near Axis Bank ATM',
    'Opposite the petrol pump',
    'Behind the blue temple',
  ],
  confirmQuestion: 'Is this the right location?',
  teachMode: 'GPS fix is good. What do you call this place?',
  teachQuestion: 'Name this location',
  whisperMode: 'Whisper mode',
  holdCloser: 'Hold the phone close to your mouth',
  noSpeech: 'No speech detected. Try again.',
  notAllowed: 'Microphone not allowed. Check browser settings.',
  networkError: 'Network error. Please retry.',
  noTTS: 'Voice unavailable. Read the text below.',
  driverLink: 'Driver link',
  arrived: 'Arrived!',
  memoryTitle: 'Saved Places',
  memoryEmpty: 'No saved places yet.',
  exportGeoJSON: 'Export GeoJSON',
  emergencyTitle: 'Emergency',
  call112: 'Call 112',
  shareLocation: 'Share Location',
  disclaimer: 'Not connected to any official emergency service.',
  footer: '© OpenStreetMap contributors • DIGIPIN by India Post',
  langLabel: 'Language',
};

const mr: Translations = {
  appName: 'पत्ता बोला',
  tagline: 'आपल्या आवाजात आपला पत्ता',
  speakAddress: 'आपला पत्ता सांगा',
  orType: 'किंवा येथे टाइप करा',
  listening: 'ऐकतो आहे...',
  processing: 'शोधत आहे...',
  tapMicToStart: 'माइक दाबा आणि बोला',
  confirm: 'हो, बरोबर आहे',
  retry: 'पुन्हा सांगा',
  shareDriver: 'ड्रायव्हरला पाठवा',
  emergency: 'आपत्कालीन',
  pinFound: 'जागा सापडली!',
  noPinFound: 'जागा सापडली नाही',
  whyThisPin: 'हा पिन का?',
  confidence: 'विश्वास',
  digipin: 'DIGIPIN',
  copy: 'कॉपी करा',
  copied: 'कॉपी झाले!',
  sendWhatsApp: 'WhatsApp वर पाठवा',
  samplePhrases: ['शाळेच्या समोर', 'मंदिराजवळ', 'हॉस्पिटलच्या मागे'],
  confirmQuestion: 'ही बरोबर जागा आहे का?',
  teachMode: 'GPS ची जागा बरोबर आहे. तुम्ही याला काय म्हणता?',
  teachQuestion: 'या जागेचे नाव सांगा',
  whisperMode: 'हळू बोलण्याचा मोड',
  holdCloser: 'फोन तोंडाजवळ धरा',
  noSpeech: 'काही ऐकू नाही. पुन्हा सांगा.',
  notAllowed: 'मायक्रोफोनला परवानगी नाही.',
  networkError: 'नेटवर्क त्रुटी.',
  noTTS: 'आवाज उपलब्ध नाही.',
  driverLink: 'ड्रायव्हर लिंक',
  arrived: 'पोहोचलो!',
  memoryTitle: 'जतन केलेल्या जागा',
  memoryEmpty: 'कोणतीही जागा जतन केलेली नाही.',
  exportGeoJSON: 'GeoJSON निर्यात',
  emergencyTitle: 'आपत्कालीन',
  call112: '112 वर कॉल करा',
  shareLocation: 'स्थान शेअर करा',
  disclaimer: 'कोणत्याही अधिकृत आपत्कालीन सेवेशी जोडलेले नाही.',
  footer: '© OpenStreetMap योगदानकर्ते • DIGIPIN: इंडिया पोस्ट',
  langLabel: 'भाषा',
};

const ta: Translations = {
  appName: 'பதா போலோ',
  tagline: 'உங்கள் குரலில் உங்கள் முகவரி',
  speakAddress: 'உங்கள் இடம் சொல்லுங்கள்',
  orType: 'அல்லது இங்கே தட்டச்சு செய்யுங்கள்',
  listening: 'கேட்கிறோம்...',
  processing: 'தேடுகிறோம்...',
  tapMicToStart: 'மைக்கை அழுத்தி பேசுங்கள்',
  confirm: 'ஆமா, சரி',
  retry: 'மீண்டும் சொல்லுங்கள்',
  shareDriver: 'ஓட்டுனருக்கு அனுப்பு',
  emergency: 'அவசரகாலம்',
  pinFound: 'இடம் கண்டுபிடிக்கப்பட்டது!',
  noPinFound: 'இடம் கண்டுபிடிக்கவில்லை',
  whyThisPin: 'இந்த பின் ஏன்?',
  confidence: 'நம்பகத்தன்மை',
  digipin: 'DIGIPIN',
  copy: 'நகலெடு',
  copied: 'நகலெடுக்கப்பட்டது!',
  sendWhatsApp: 'WhatsApp-ல் அனுப்பு',
  samplePhrases: ['பஸ் ஸ்டாண்ட் எதிரில்', 'கோவிலுக்கு பக்கத்தில்', 'ஆஸ்பத்திரி பின்னால்'],
  confirmQuestion: 'இது சரியான இடமா?',
  teachMode: 'GPS சரியாக உள்ளது. இந்த இடத்தை என்ன என்று அழைக்கிறீர்கள்?',
  teachQuestion: 'இந்த இடத்தின் பெயர் சொல்லுங்கள்',
  whisperMode: 'மெல்லிய குரல் முறை',
  holdCloser: 'போனை வாயருகில் வையுங்கள்',
  noSpeech: 'ஒன்றும் கேட்கவில்லை. மீண்டும் முயற்சிக்கவும்.',
  notAllowed: 'மைக் அனுமதி இல்லை.',
  networkError: 'நெட்வொர்க் பிழை.',
  noTTS: 'குரல் கிடைக்கவில்லை.',
  driverLink: 'ஓட்டுனர் இணைப்பு',
  arrived: 'வந்துவிட்டோம்!',
  memoryTitle: 'சேமித்த இடங்கள்',
  memoryEmpty: 'இடங்கள் எதுவும் சேமிக்கவில்லை.',
  exportGeoJSON: 'GeoJSON ஏற்றுமதி',
  emergencyTitle: 'அவசரகாலம்',
  call112: '112 அழைக்கவும்',
  shareLocation: 'இடத்தை பகிர்',
  disclaimer: 'எந்த அதிகாரப்பூர்வ அவசர சேவையிலும் இணைக்கப்படவில்லை.',
  footer: '© OpenStreetMap பங்களிப்பாளர்கள் • DIGIPIN: இந்தியா போஸ்ட்',
  langLabel: 'மொழி',
};

export const TRANSLATIONS: Record<Lang, Translations> = { hi, en, mr, ta };

export const LANG_NAMES: Record<Lang, string> = {
  hi: 'हिन्दी',
  en: 'English',
  mr: 'मराठी',
  ta: 'தமிழ்',
};

export const STT_LANG: Record<Lang, string> = {
  hi: 'hi-IN',
  en: 'en-IN',
  mr: 'mr-IN',
  ta: 'ta-IN',
};
