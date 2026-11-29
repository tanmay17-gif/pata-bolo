"""
Pure parsers for the short spoken answers of the voice guide (hi, en, mr, ta).

Answers are matched as whole words, never as substrings ("hoon" is not "ho").
Speech engines mix scripts, so every language's words are always tried.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

STEP_M = 0.75   # one walking step
FOOT_M = 0.3
NEAR_M = 3.0


def tokens(text: str) -> list[str]:
    """Words, lower-cased, with spelling variants (nukta, chandrabindu, digits) unified."""
    value = unicodedata.normalize("NFKD", text or "").replace("़", "").replace("ँ", "ं")
    value = unicodedata.normalize("NFC", value).casefold().replace("'", "").replace("’", "")
    value = value.translate(str.maketrans("०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯", "01234567890123456789"))
    value = re.sub(r"(\d)([^\d\s.,])", r"\1 \2", value)  # "20m" -> "20 m"
    return [t for t in re.split(r"[\s.,!?;:।|\"()\-]+", value) if t]


def _contains(words: list[str], phrase: str) -> bool:
    """Whole-word phrase match. Indian-script words of 3+ characters also match with suffixes."""
    parts = tokens(phrase)
    size = len(parts)
    for start in range(len(words) - size + 1):
        window = words[start:start + size]
        if all(w == p or (not p.isascii() and len(p) >= 3 and w.startswith(p)) for w, p in zip(window, parts)):
            return True
    return False


def _any(words: list[str], phrases: str) -> bool:
    return any(_contains(words, p) for p in phrases.split("|"))


_FRONT = ("front|ahead|opposite|saamne|samne|aage|सामने|आगे|samor|pudhe|समोर|पुढे|"
          "munnadi|munnaal|ethir|edhir|ethirla|முன்னால|முன்னாடி|எதிர")
_BEHIND = ("behind|back|peeche|piche|pichhe|पीछे|maage|mage|मागे|मागच|pinnadi|பின்னாடி|பின்னால|பின்புற")
_LEFT = ("left|baye|baayein|bayen|bayi|baayi|बाएं|बायें|बाईं|बाई|बांय|dava|davya|davikade|डाव|"
         "idathu|idadhu|edathu|இடது|இடப்|இடதுபுற")
_RIGHT = ("right|daye|daayein|dayen|dayi|daayi|दाएं|दायें|दाईं|दाई|दांय|ujva|ujvya|ujavikade|उजव|"
          "valathu|valadhu|வலது|வலப்|வலதுபுற")
_NO = ("no|nope|not|nahi|nahin|nai|galat|wrong|नहीं|नही|गलत|nako|नको|नाही|चूक|चुकीच|illa|illai|thappu|இல்ல|தப்பு")
_YES = ("yes|yeah|yep|ok|okay|correct|right|haan|han|haa|ha|ji|sahi|theek|thik|हां|हा|जी|सही|ठीक|"
        "ho|hoy|barobar|हो|होय|बरोबर|aama|ama|aamam|sari|seri|ஆமா|ஆம்|சரி")
_NEAR = ("right here|very close|just here|bilkul paas|bilkul pass|paas hi|yahin pe|बिल्कुल पास|बिलकुल पास|पास ही|"
         "agdi javal|अगदी जवळ|ithech|इथेच|pakkathula|பக்கத்துல|பக்கத்திலேயே|இங்கேதான்")
_UNSURE = ("pata nahi|nahi pata|maloom nahi|dont know|do not know|not sure|पता नहीं|मालूम नहीं|माहित नाही|"
           "theriyala|theriyathu|தெரியல|தெரியாது")
_REPEAT = ("repeat|again|pardon|phir se|fir se|dobara|kya kaha|फिर से|दोबारा|क्या कहा|punha|पुन्हा|"
           "thirumba|marubadi|திரும்ப|மறுபடி")

_METRE = "m|meter|meters|metre|metres|mtr|मीटर|மீட்டர"
# "காலடி" (a footstep) is listed with steps; a bare "அடி" or "feet" is a foot.
_STEP = "step|steps|kadam|kadham|कदम|pavle|paul|पावल|पाऊल|kaaladi|காலடி|ஸ்டெப"
_FOOT = "feet|foot|ft|fut|phut|फुट|फीट|adi|அடி"

_NUMBER_GROUPS = {
    1: "one|ek|एक|onnu|ஒன்று|ஒரு", 2: "two|do|don|दो|दोन|rendu|ரெண்டு|இரண்டு", 3: "three|teen|तीन|moonu|மூணு|மூன்று",
    4: "four|char|chaar|चार|naalu|நாலு|நான்கு", 5: "five|paanch|panch|पांच|पाच|anju|அஞ்சு|ஐந்து",
    6: "six|chhe|chah|saha|छह|छे|सहा|aaru|ஆறு", 7: "seven|saat|सात|ezhu|ஏழு", 8: "eight|aath|आठ|ettu|எட்டு",
    9: "nine|nau|nav|नौ|नऊ|onbathu|ஒன்பது", 10: "ten|das|दस|daha|दहा|pathu|பத்து",
    11: "eleven|gyarah|ग्यारह|अकरा|பதினொன்று", 12: "twelve|barah|बारह|बारा|pannendu|பன்னிரண்டு",
    13: "thirteen|terah|तेरह|तेरा", 14: "fourteen|chaudah|चौदह|चौदा",
    15: "fifteen|pandrah|pandhra|पंद्रह|पंधरा|pathinanju|பதினைந்து|பதினஞ்சு",
    16: "sixteen|solah|सोलह|सोळा", 17: "seventeen|satrah|सत्रह|सतरा", 18: "eighteen|atharah|अठारह|अठरा",
    19: "nineteen|unnis|उन्नीस|एकोणीस", 20: "twenty|bees|vees|बीस|वीस|irupathu|irubathu|இருபது",
    25: "pachees|pachis|पच्चीस|पंचवीस|irupathanju|இருபத்தைந்து|இருபத்தஞ்சு",
    30: "thirty|tees|तीस|muppathu|முப்பது", 35: "paintees|पैंतीस|पस्तीस",
    40: "forty|chalis|chaalis|चालीस|चाळीस|narpathu|நாற்பது", 45: "paintalis|पैंतालीस|पंचेचाळीस",
    50: "fifty|pachas|pachaas|pannas|पचास|पन्नास|ambathu|aimbathu|ஐம்பது|அம்பது",
    60: "sixty|saath|साठ|arubathu|அறுபது", 70: "seventy|sattar|सत्तर|ezhupathu|எழுபது",
    75: "pachhattar|पचहत्तर|पंच्याहत्तर", 80: "eighty|assi|अस्सी|ऐंशी|enbathu|எண்பது",
    90: "ninety|nabbe|नब्बे|नव्वद|thonnooru|தொண்ணூறு", 100: "hundred|sau|shambhar|सौ|शंभर|nooru|நூறு",
}
_NUMBERS = {" ".join(tokens(word)): n for n, words in _NUMBER_GROUPS.items() for word in words.split("|")}
# "do" and "don" are also ordinary words; they count only next to a unit or in a very short answer.
_AMBIGUOUS_NUMBERS = {"do", "don"}


def parse_direction(text: str, lang: str = "hi") -> Optional[str]:
    """Which side of the customer: "front", "left", "right" or "behind". None if unsure."""
    words = tokens(text)
    found = [name for name, phrases in
             (("front", _FRONT), ("left", _LEFT), ("right", _RIGHT), ("behind", _BEHIND))
             if _any(words, phrases)]
    return found[0] if len(found) == 1 else None


def parse_yes_no(text: str, lang: str = "hi") -> Optional[bool]:
    words = tokens(text)
    if _any(words, _UNSURE):  # "pata nahi" is not a "no"
        return None
    if _any(words, _NO):
        return False
    return True if _any(words, _YES) else None


def is_repeat(text: str) -> bool:
    return _any(tokens(text), _REPEAT)


def _number(words: list[str]) -> Optional[float]:
    has_unit = _any(words, f"{_METRE}|{_STEP}|{_FOOT}")
    for i, word in enumerate(words):
        if word.isdigit():
            return float(word)
        value = _NUMBERS.get(word)
        if value is None or (word in _AMBIGUOUS_NUMBERS and not has_unit and len(words) > 2):
            continue
        nxt = _NUMBERS.get(words[i + 1]) if i + 1 < len(words) else None
        if nxt == 100 and value < 10:
            return float(value * 100)           # "ek sau"
        if nxt and nxt < 10 and value >= 20 and value % 10 == 0:
            return float(value + nxt)           # "twenty five"
        return float(value)
    return None


def parse_distance_m(text: str, lang: str = "hi") -> Optional[float]:
    """Metres. A bare number answers "how many steps?", so it counts as steps."""
    words = tokens(text)
    number = _number(words)
    if number is None:
        return NEAR_M if _any(words, _NEAR) else None
    if _any(words, _METRE):
        metres = number
    elif _any(words, _STEP):
        metres = number * STEP_M
    elif _any(words, _FOOT):
        metres = number * FOOT_M
    else:
        metres = number * STEP_M
    return max(2.0, min(150.0, metres))


# "Save this as my door": a save verb and a home/door word in the same sentence.
_SAVE = ("save|store|remember|yaad|सेव|सहेज|याद|jatan|जतन|सेव्ह|lakshat|लक्षात|"
         "semi|semikka|சேமி|நினைவில்|சேவ்")
_DOOR = ("door|home|house|address|ghar|darwaza|darwaja|pata|घर|दरवाज|पता|daar|दार|पत्ता|"
         "veedu|vaasal|vasal|வீடு|வீட|வாசல|முகவரி")


def wants_door_saved(text: str) -> bool:
    """Did the customer ask to save where they are as their door?"""
    words = tokens(text)
    return _any(words, _SAVE) and _any(words, _DOOR)
