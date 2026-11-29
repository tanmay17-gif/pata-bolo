import React, { useContext } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, ShieldCheck } from 'lucide-react';
import { LangContext } from '../App';
import { type Lang } from '../i18n/translations';

const PRIVACY_COPY: Record<Lang, {
  title: string;
  intro: string;
  points: Array<{ heading: string; body: string }>;
  back: string;
}> = {
  en: {
    title: 'Privacy Policy',
    intro: 'Pata Bolo is built to help you describe and share your location without tracking you.',
    points: [
      {
        heading: 'Voice and audio',
        body: 'Speech is processed either by the on-device model inside this server or your browser speech service. Audio clips are processed in memory and immediately discarded — never written to disk or logged.',
      },
      {
        heading: 'Transcripts and coordinates',
        body: 'Spoken transcripts and exact GPS coordinates are not written to server logs. Share links expire automatically after 6 hours.',
      },
      {
        heading: 'Opt-in landmark memory',
        body: 'Helping improve the map is off by default. If you turn it on in Settings, only confirmed landmark names snapped to a DIGIPIN cell are saved, with no user ID. Public GeoJSON exports require 3+ confirmations and are coarsened to level 9.',
      },
      {
        heading: 'Saved door and local landmarks (calls)',
        body: 'Your door is saved only if you ask for it, by saying “save this as my door” or tapping that button. It is private to you, under an anonymous device code. Rides and pickups save no door. Shop or building names you mention are saved at that position; other callers see such a name only after a driver arrives there or two callers report it. Remove it all with “Delete my saved data” on the call screen.',
      },
      {
        heading: 'Private speech mode',
        body: 'Turn on Private speech in Settings to restrict speech recognition strictly to our on-device engine and never invoke the browser speech service.',
      },
    ],
    back: 'Back',
  },
  hi: {
    title: 'गोपनीयता नीति',
    intro: 'पता बोलो आपकी लोकेशन बिना किसी ट्रैकिंग के साझा करने के लिए बनाया गया है।',
    points: [
      {
        heading: 'आवाज़ और ऑडियो',
        body: 'आवाज़ को ऑन-डिवाइस इंजन या ब्राउज़र की स्पीच सेवा से समझा जाता है। ऑडियो को केवल मेमोरी में प्रोसेस करके तुरंत हटा दिया जाता है — इसे कभी सेव या लॉग नहीं किया जाता।',
      },
      {
        heading: 'बोल और लोकेशन',
        body: 'आपके बोले गए शब्द और सटीक GPS निर्देशांक सर्वर लॉग में नहीं लिखे जाते। ड्राइवर लिंक 6 घंटे बाद अपने आप समाप्त हो जाते हैं।',
      },
      {
        heading: 'मैप सुधारने में मदद (वैकल्पिक)',
        body: 'यह विकल्प डिफ़ॉल्ट रूप से बंद रहता है। यदि आप इसे सेटिंग्स में चालू करते हैं, तो केवल DIGIPIN सेल से जुड़ा लैंडमार्क नाम सहेजा जाता है, बिना किसी यूज़र आईडी के।',
      },
      {
        heading: 'सहेजा गया दरवाज़ा और लोकल लैंडमार्क (कॉल)',
        body: 'आपका दरवाज़ा तभी सहेजा जाता है जब आप खुद कहें “इसे मेरे घर के रूप में सेव करो” या वह बटन दबाएँ। यह सिर्फ़ आपको दिखता है, एक गुमनाम डिवाइस कोड के साथ। राइड या पिकअप में कोई दरवाज़ा सेव नहीं होता। आपके बताए दुकान या इमारत के नाम उसी स्थान पर सहेजे जाते हैं; दूसरे कॉलर को नाम तभी दिखता है जब ड्राइवर वहाँ पहुँचे या दो कॉलर बताएँ। कॉल स्क्रीन पर “Delete my saved data” से सब हटाएँ।',
      },
      {
        heading: 'प्राइवेट स्पीच मोड',
        body: 'सेटिंग्स में प्राइवेट स्पीच चालू करने पर केवल ऑन-डिवाइस इंजन का उपयोग होता है, ब्राउज़र की बाहरी स्पीच सेवा का नहीं।',
      },
    ],
    back: 'वापस',
  },
  mr: {
    title: 'गोपनीयता धोरण',
    intro: 'पता बोलो तुमची लोकेशन ट्रॅकिंगशिवाय शेअर करण्यासाठी बनवले आहे.',
    points: [
      {
        heading: 'आवाज आणि ऑडिओ',
        body: 'आवाज ऑन-डिव्हाइस मॉडेल किंवा ब्राउझर स्पीच सेवेद्वारे प्रक्रिया केला जातो. ऑडिओ फक्त मेमरीमध्ये वापरून लगेच नष्ट केला जातो — कधीही सेव्ह किंवा लॉग केला जात नाही.',
      },
      {
        heading: 'मजकूर आणि निर्देशांक',
        body: 'तुमचे बोललेले शब्द आणि अचूक GPS सर्व्हर लॉगमध्ये ठेवले जात नाहीत. ड्रायव्हर लिंक 6 तासांनी आपोआप कालबाह्य होतात.',
      },
      {
        heading: 'नकाशा सुधारणा (ऐच्छिक)',
        body: 'ही सोय डीफॉल्ट बंद असते. तुम्ही Settings मध्ये चालू केल्यास फक्त DIGIPIN सेलशी जोडलेले ठिकाणाचे नाव जतन केले जाते.',
      },
      {
        heading: 'जतन केलेले दार आणि स्थानिक खुणा (कॉल)',
        body: 'तुम्ही “हे माझे घर म्हणून जतन करा” असे सांगितले किंवा ते बटण दाबले तरच तुमचे दार जतन होते. ते निनावी डिव्हाइस कोडसह फक्त तुम्हालाच दिसते. राईड किंवा पिकअपमध्ये कोणतेही दार जतन होत नाही. तुम्ही सांगितलेली दुकान किंवा इमारतीची नावे त्याच जागी जतन होतात; ड्रायव्हर तिथे पोहोचल्यावर किंवा दोन कॉलरनी सांगितल्यावरच इतरांना नाव दिसते. कॉल स्क्रीनवरील “Delete my saved data” ने सर्व काढा.',
      },
      {
        heading: 'खाजगी आवाज मोड',
        body: 'Settings मध्ये Private speech चालू केल्यास फक्त ऑन-डिव्हाइस इंजिन वापरले जाते.',
      },
    ],
    back: 'मागे',
  },
  ta: {
    title: 'தனியுரிமைக் கொள்கை',
    intro: 'பதா போலோ உங்களைப் பின்தொடராமல் உங்கள் இருப்பிடத்தைப் பகிர உதவுகிறது.',
    points: [
      {
        heading: 'குரல் மற்றும் ஆடியோ',
        body: 'பேச்சு இந்தச் சேவையகத்தின் மாதிரி அல்லது உலாவி சேவையால் செயலாக்கப்படுகிறது. ஆடியோ நினைவகத்தில் மட்டுமே செயலாக்கப்பட்டு உடனே அழிக்கப்படுகிறது; சேமிக்கப்படுவதில்லை.',
      },
      {
        heading: 'உரை மற்றும் இருப்பிடம்',
        body: 'பேசிய உரையும் துல்லியமான GPS ஆயத்தொலைவுகளும் பதிவுகளில் சேமிக்கப்படுவதில்லை. ஓட்டுநர் இணைப்புகள் 6 மணி நேரத்தில் காலாவதியாகும்.',
      },
      {
        heading: 'வரைபட மேம்பாடு (விருப்பத் தேர்வு)',
        body: 'இயல்புநிலையில் இது அணைக்கப்பட்டிருக்கும். Settings-ல் இயக்கினால் மட்டுமே DIGIPIN உடன் இணைக்கப்பட்ட அடையாளப் பெயர் சேமிக்கப்படும்.',
      },
      {
        heading: 'சேமித்த வாசல் மற்றும் உள்ளூர் அடையாளங்கள் (அழைப்பு)',
        body: '“இதை என் வீடாக சேமி” என்று நீங்கள் சொன்னால் அல்லது அந்தப் பொத்தானை அழுத்தினால் மட்டுமே உங்கள் வாசல் சேமிக்கப்படும். அது அநாமதேய சாதனக் குறியீட்டில் உங்களுக்கு மட்டுமே தெரியும். சவாரி, பிக்அப் அழைப்புகளில் வாசல் சேமிக்கப்படாது. நீங்கள் சொன்ன கடை அல்லது கட்டடப் பெயர்கள் அந்த இடத்தில் சேமிக்கப்படும்; ஓட்டுநர் அங்கு வந்த பிறகு அல்லது இருவர் தெரிவித்த பிறகே மற்றவர்களுக்குத் தெரியும். அழைப்புத் திரையில் “Delete my saved data” மூலம் அனைத்தையும் நீக்கலாம்.',
      },
      {
        heading: 'தனிப்பட்ட பேச்சு முறை',
        body: 'Settings-ல் Private speech இயக்கினால் உலாவி பேச்சு சேவை பயன்படுத்தப்படாது.',
      },
    ],
    back: 'பின்',
  },
};

export default function PrivacyPage() {
  const { lang } = useContext(LangContext);
  const navigate = useNavigate();
  const copy = PRIVACY_COPY[lang] || PRIVACY_COPY.en;

  return (
    <div className="p-4 flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <button
          className="btn btn-secondary"
          onClick={() => navigate(-1)}
          aria-label={copy.back}
          style={{ minHeight: 44, padding: '8px 12px' }}
        >
          <ArrowLeft size={18} aria-hidden="true" />
          {copy.back}
        </button>
        <div className="flex items-center gap-2">
          <ShieldCheck size={20} color="var(--accent)" strokeWidth={1.75} aria-hidden="true" />
          <h2>{copy.title}</h2>
        </div>
      </div>

      <p className="text-sm text-muted">{copy.intro}</p>

      <div className="flex flex-col gap-3">
        {copy.points.map(pt => (
          <div key={pt.heading} className="card">
            <h3>{pt.heading}</h3>
            <p className="text-sm text-muted mt-2" style={{ lineHeight: 1.65 }}>
              {pt.body}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
