// Whisper mode & Web Audio 16 kHz WAV capture
// Includes: 80 Hz high-pass filter, DynamicsCompressor, gain normalisation (-3 dBFS),
// real input level metering, and energy-based end-of-speech (0.7 s silence, 1.2 s while the
// utterance is still shorter than 0.8 s of speech; max 12 s).

export interface WhisperStream {
  stream: MediaStream;
  analyser: AnalyserNode;
  stop: () => void;
}

export async function startWhisperStream(): Promise<WhisperStream> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });
  const ctx = new AudioContext();
  const src = ctx.createMediaStreamSource(stream);
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 256;
  src.connect(analyser);

  return {
    stream,
    analyser,
    stop: () => {
      stream.getTracks().forEach(t => t.stop());
      ctx.close().catch(() => {});
    },
  };
}

export function getLevel(analyser: AnalyserNode): number {
  const buf = new Uint8Array(analyser.frequencyBinCount);
  analyser.getByteFrequencyData(buf);
  const avg = buf.reduce((a, b) => a + b, 0) / buf.length;
  return Math.min(1, avg / 96);
}

export function vibrate(pattern: number | number[] = 100): void {
  if (typeof navigator !== 'undefined' && 'vibrate' in navigator) {
    navigator.vibrate(pattern);
  }
}

export interface RecorderOptions {
  whisper: boolean;
  onLevel?: (level: number) => void;
  onSilenceEnd?: (wavBlob: Blob) => void;
  maxDurationMs?: number;
  silenceDurationMs?: number;
}

/** Silence end-point defaults (ms). */
export const SILENCE_MS = 700;
export const SHORT_START_SILENCE_MS = 1200;
export const SHORT_START_SPEECH_MS = 800;

/**
 * Silence needed before ending the utterance. People often pause after a short start
 * ("Main... Hari Sweets ke saamne"), so keep the longer wait until 800 ms of speech.
 */
export function requiredSilenceMs(speechMs: number, baseMs: number = SILENCE_MS): number {
  return speechMs < SHORT_START_SPEECH_MS ? Math.max(baseMs, SHORT_START_SILENCE_MS) : baseMs;
}

export interface AudioRecorderHandle {
  stop: () => Promise<Blob>;
  abort: () => void;
}

/** Encode Float32Array samples (16 kHz mono) to a 16-bit PCM WAV Blob. */
export function encodeWavPCM16(samples: Float32Array, sampleRate = 16000): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);

  const writeStr = (offset: number, str: string) => {
    for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
  };

  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, 'data');
  view.setUint32(40, samples.length * 2, true);

  let offset = 44;
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    offset += 2;
  }

  return new Blob([buffer], { type: 'audio/wav' });
}

/** Resample arbitrary AudioBuffer to 16 kHz mono Float32Array and normalise toward -3 dBFS in whisper mode. */
async function resampleTo16kMono(
  chunks: Float32Array[],
  inputSampleRate: number,
  whisper: boolean,
): Promise<Float32Array> {
  const totalLen = chunks.reduce((acc, c) => acc + c.length, 0);
  if (totalLen === 0) return new Float32Array(0);

  const merged = new Float32Array(totalLen);
  let pos = 0;
  for (const c of chunks) {
    merged.set(c, pos);
    pos += c.length;
  }

  // Normalise peak toward -3 dBFS (~0.707) in whisper mode
  if (whisper) {
    let peak = 0;
    for (let i = 0; i < merged.length; i++) {
      const a = Math.abs(merged[i]);
      if (a > peak) peak = a;
    }
    if (peak > 0.002) {
      const targetPeak = 0.707; // -3 dBFS
      const gain = Math.min(10.0, targetPeak / peak);
      for (let i = 0; i < merged.length; i++) {
        merged[i] = Math.max(-1, Math.min(1, merged[i] * gain));
      }
    }
  }

  if (inputSampleRate === 16000) return merged;

  const targetLen = Math.max(1, Math.round((merged.length * 16000) / inputSampleRate));
  const offline = new OfflineAudioContext(1, targetLen, 16000);
  const srcBuffer = offline.createBuffer(1, merged.length, inputSampleRate);
  srcBuffer.copyToChannel(merged, 0);

  const src = offline.createBufferSource();
  src.buffer = srcBuffer;

  if (whisper) {
    const hp = offline.createBiquadFilter();
    hp.type = 'highpass';
    hp.frequency.value = 80;
    const comp = offline.createDynamicsCompressor();
    comp.threshold.value = -24;
    comp.ratio.value = 4;
    src.connect(hp);
    hp.connect(comp);
    comp.connect(offline.destination);
  } else {
    src.connect(offline.destination);
  }

  src.start(0);
  const rendered = await offline.startRendering();
  return rendered.getChannelData(0);
}

/**
 * Start Web Audio capture -> 16 kHz mono WAV with energy-based end-of-speech.
 * Whisper mode uses 80 Hz high-pass, compression, -3 dBFS gain, and lower silence threshold.
 */
export async function startAudioRecorder(opts: RecorderOptions): Promise<AudioRecorderHandle> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });

  const ctx = new AudioContext();
  const src = ctx.createMediaStreamSource(stream);

  const analyser = ctx.createAnalyser();
  analyser.fftSize = 256;

  // DSP chain
  let tail: AudioNode = src;
  if (opts.whisper) {
    const highpass = ctx.createBiquadFilter();
    highpass.type = 'highpass';
    highpass.frequency.value = 80;

    const compressor = ctx.createDynamicsCompressor();
    compressor.threshold.value = -24;
    compressor.knee.value = 12;
    compressor.ratio.value = 4;

    const gain = ctx.createGain();
    gain.gain.value = 1.8;

    tail.connect(highpass);
    highpass.connect(compressor);
    compressor.connect(gain);
    tail = gain;
  }

  tail.connect(analyser);

  const processor = ctx.createScriptProcessor(4096, 1, 1);
  const chunks: Float32Array[] = [];
  let finished = false;
  let hasSpoken = false;
  let lastSpeechAt = performance.now();
  const startedAt = performance.now();

  const silenceThreshold = opts.whisper ? 0.012 : 0.025;
  const baseSilenceMs = opts.silenceDurationMs ?? SILENCE_MS;
  let speechMs = 0;
  const maxMs = opts.maxDurationMs ?? 12000;

  // Mute sink to avoid feedback
  const zeroGain = ctx.createGain();
  zeroGain.gain.value = 0;

  const cleanup = () => {
    try { processor.disconnect(); } catch {}
    try { zeroGain.disconnect(); } catch {}
    try { src.disconnect(); } catch {}
    stream.getTracks().forEach(t => t.stop());
    ctx.close().catch(() => {});
  };

  const finishAndEncode = async (): Promise<Blob> => {
    if (finished) return new Blob([], { type: 'audio/wav' });
    finished = true;
    const sr = ctx.sampleRate;
    cleanup();
    const resampled = await resampleTo16kMono(chunks, sr, opts.whisper);
    return encodeWavPCM16(resampled, 16000);
  };

  processor.onaudioprocess = (e: AudioProcessingEvent) => {
    if (finished) return;
    const input = e.inputBuffer.getChannelData(0);
    chunks.push(new Float32Array(input));

    // RMS energy
    let sumSq = 0;
    for (let i = 0; i < input.length; i++) sumSq += input[i] * input[i];
    const rms = Math.sqrt(sumSq / input.length);
    const level = Math.min(1, rms * (opts.whisper ? 8 : 5));
    opts.onLevel?.(level);

    const now = performance.now();
    if (rms > silenceThreshold) {
      hasSpoken = true;
      lastSpeechAt = now;
      speechMs += (input.length / ctx.sampleRate) * 1000;
    }

    const elapsed = now - startedAt;
    const silenceElapsed = now - lastSpeechAt;

    if (elapsed >= maxMs || (hasSpoken && silenceElapsed >= requiredSilenceMs(speechMs, baseSilenceMs))) {
      finishAndEncode().then(blob => opts.onSilenceEnd?.(blob)).catch(() => {});
    }
  };

  tail.connect(processor);
  processor.connect(zeroGain);
  zeroGain.connect(ctx.destination);

  return {
    stop: finishAndEncode,
    abort: () => {
      finished = true;
      cleanup();
    },
  };
}
