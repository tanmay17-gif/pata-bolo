import { useEffect, useState } from 'react';
import { fmtTimer } from './format';

export default function CallTimer() {
  const [sec, setSec] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setSec(s => s + 1), 1000);
    return () => clearInterval(timer);
  }, []);
  return <span className="call-timer" aria-label={`Call duration ${fmtTimer(sec)}`}>{fmtTimer(sec)}</span>;
}
