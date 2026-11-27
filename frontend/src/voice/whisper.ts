// Whisper mode: getUserMedia + level meter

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
      ctx.close();
    },
  };
}

export function getLevel(analyser: AnalyserNode): number {
  const buf = new Uint8Array(analyser.frequencyBinCount);
  analyser.getByteFrequencyData(buf);
  const avg = buf.reduce((a, b) => a + b, 0) / buf.length;
  return Math.min(1, avg / 128);
}

export function vibrate(pattern: number | number[] = 100): void {
  if ('vibrate' in navigator) navigator.vibrate(pattern);
}
