# STT Evaluation Table

This table is filled in by the team from real recordings.
Target: under 2 s decode latency for a 5 s clip on CPU.

> [!NOTE] Fill this table with actual recordings before claiming accuracy numbers.
> Never publish guessed or extrapolated numbers.

## Methodology

1. Record 10 phrases per language from a real speaker.
2. Send each as a 16 kHz mono WAV to `POST /api/stt`.
3. Record the `ms` field from the response.
4. Compare `text` output to the reference phrase.

## Hindi (hi)

| # | Phrase | Reference | STT Output | Match? | Latency (ms) |
|---|--------|-----------|------------|--------|--------------|
| 1 | हरि स्वीट्स के सामने हूँ | | | | |
| 2 | नीले मंदिर के पीछे | | | | |
| 3 | अंधेरी स्टेशन के बाहर | | | | |
| 4 | बैंक के बगल में | | | | |
| 5 | दूसरे गेट पर | | | | |
| 6 | तीसरी मंज़िल पर | | | | |
| 7 | मुख्य चौक के पास | | | | |
| 8 | मेडिकल स्टोर के सामने | | | | |
| 9 | पेट्रोल पंप के पीछे | | | | |
| 10 | मेरे घर के सामने किराना है | | | | |

## Marathi (mr)

| # | Phrase | Reference | STT Output | Match? | Latency (ms) |
|---|--------|-----------|------------|--------|--------------|
| 1 | हरी मिठाईच्या समोर | | | | |
| 2 | निळ्या मंदिराच्या मागे | | | | |
| 3 | शाळेच्या बाहेर | | | | |
| 4 | बँकेच्या बाजूला | | | | |
| 5 | दुसऱ्या गेटपाशी | | | | |
| 6 | तिसऱ्या मजल्यावर | | | | |
| 7 | मुख्य चौकाजवळ | | | | |
| 8 | मेडिकलच्या समोर | | | | |
| 9 | पेट्रोल पंपाच्या मागे | | | | |
| 10 | किराणा दुकानाजवळ | | | | |

## Tamil (ta)

| # | Phrase | Reference | STT Output | Match? | Latency (ms) |
|---|--------|-----------|------------|--------|--------------|
| 1 | ஹரி இனிப்பு கடை முன்னால் | | | | |
| 2 | நீல கோயிலுக்கு பின்னால் | | | | |
| 3 | பள்ளிக்கூட வெளியே | | | | |
| 4 | வங்கி அருகில் | | | | |
| 5 | இரண்டாவது கேட்டில் | | | | |
| 6 | மூன்றாவது தளத்தில் | | | | |
| 7 | முக்கிய சந்தில் | | | | |
| 8 | மருந்துக் கடை முன்னால் | | | | |
| 9 | பெட்ரோல் பம்ப் பின்னால் | | | | |
| 10 | கிராசரி கடை அருகில் | | | | |

## English (en)

| # | Phrase | Reference | STT Output | Match? | Latency (ms) |
|---|--------|-----------|------------|--------|--------------|
| 1 | In front of Hari Sweets | | | | |
| 2 | Behind the blue temple | | | | |
| 3 | Outside Andheri station | | | | |
| 4 | Next to the bank | | | | |
| 5 | At the second gate | | | | |
| 6 | On the third floor | | | | |
| 7 | Near the main chowk | | | | |
| 8 | In front of the medical store | | | | |
| 9 | Behind the petrol pump | | | | |
| 10 | Near the grocery store | | | | |

## Summary

| Language | WER (%) | Avg Latency (ms) | Measured by | Date |
|----------|---------|-----------------|-------------|------|
| hi | — | — | | |
| mr | — | — | | |
| ta | — | — | | |
| en | — | — | | |

> [!IMPORTANT] Fill this table with real measurements before final submission.
