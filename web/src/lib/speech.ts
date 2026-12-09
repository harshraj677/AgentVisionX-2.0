/** Browser speech: SpeechRecognition for listening and speechSynthesis for speaking. Audio never reaches the AgentVision
 *  backend and nothing is recorded or stored here. (Chrome and Edge send microphone audio to their vendor's speech
 *  service to transcribe it; browsers without SpeechRecognition fall back to typed commands.) */

interface RecognitionResult {
  isFinal: boolean;
  0: { transcript: string };
}
interface RecognitionEvent {
  resultIndex: number;
  results: ArrayLike<RecognitionResult>;
}
export interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type Ctor = new () => Recognition;
const ctor = (): Ctor | null => {
  if (typeof window === 'undefined') return null;
  const w = window as unknown as { SpeechRecognition?: Ctor; webkitSpeechRecognition?: Ctor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
};

export const recognitionSupported = () => ctor() !== null;
export const synthesisSupported = () => typeof window !== 'undefined' && 'speechSynthesis' in window && typeof SpeechSynthesisUtterance !== 'undefined';

const ERRORS: Record<string, string> = {
  'not-allowed': 'Microphone access was blocked. Allow the microphone for this site in the browser, then try again.',
  'service-not-allowed': 'The browser does not allow speech recognition here. Use the text box instead.',
  'no-speech': 'No speech was heard. Try again, a little closer to the microphone.',
  'audio-capture': 'No microphone was found. Connect one, or use the text box.',
  network: 'Speech recognition needs a network connection and could not reach its service. Use the text box or try again.',
  aborted: '',
};
export const recognitionError = (code: string) => ERRORS[code] ?? `Speech recognition failed (${code}).`;

export interface Listener {
  stop: () => void;
  abort: () => void;
}

/** Starts one listening turn. `onInterim` gets the live transcript, `onFinal` the finished sentence. */
export function listen(handlers: { onInterim: (text: string) => void; onFinal: (text: string) => void; onError: (message: string) => void; onEnd: () => void }): Listener | null {
  const Recognition = ctor();
  if (!Recognition) return null;
  const r = new Recognition();
  r.lang = typeof navigator !== 'undefined' ? navigator.language || 'en-US' : 'en-US';
  r.continuous = false;
  r.interimResults = true;
  let final = '';
  r.onresult = (e) => {
    let interim = '';
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const piece = e.results[i][0].transcript;
      if (e.results[i].isFinal) final += piece;
      else interim += piece;
    }
    handlers.onInterim((final + interim).trim());
  };
  r.onerror = (e) => {
    const message = recognitionError(e.error);
    if (message) handlers.onError(message);
  };
  r.onend = () => {
    handlers.onEnd();
    if (final.trim()) handlers.onFinal(final.trim());
  };
  r.start();
  return { stop: () => r.stop(), abort: () => ((r.onend = null), r.abort()) };
}

export function speak(text: string, onEnd: () => void): boolean {
  if (!synthesisSupported() || !text) return false;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.onend = onEnd;
  u.onerror = onEnd;
  window.speechSynthesis.speak(u);
  return true;
}

export const stopSpeaking = () => {
  if (synthesisSupported()) window.speechSynthesis.cancel();
};
