"use client";

export type VoiceMode = "push" | "toggle";

export type VoicePreferences = {
  language: string;
  voiceURI: string;
  rate: number;
  muted: boolean;
  mode: VoiceMode;
};

export const DEFAULT_VOICE_PREFERENCES: VoicePreferences = {
  language: "en-US",
  voiceURI: "",
  rate: 1,
  muted: false,
  mode: "push",
};

const STORAGE_KEY = "jarvis-voice-preferences";

export function loadVoicePreferences(): VoicePreferences {
  if (typeof window === "undefined") return DEFAULT_VOICE_PREFERENCES;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_VOICE_PREFERENCES;
    const parsed = JSON.parse(raw) as Partial<VoicePreferences>;
    return { ...DEFAULT_VOICE_PREFERENCES, ...parsed };
  } catch {
    return DEFAULT_VOICE_PREFERENCES;
  }
}

export function saveVoicePreferences(preferences: VoicePreferences): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(preferences));
  } catch {
    // Storage can be unavailable in private contexts; voice still works in memory.
  }
}

export function speechRecognitionSupported(): boolean {
  return getRecognitionConstructor() !== null;
}

export function speechSynthesisSupported(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window;
}

interface SpeechRecognitionResult {
  isFinal: boolean;
  0?: { transcript: string };
}

interface SpeechRecognitionResultList {
  length: number;
  [index: number]: SpeechRecognitionResult;
}

interface SpeechRecognitionEventLike {
  results: SpeechRecognitionResultList;
}

interface SpeechRecognitionErrorEventLike {
  error: string;
}

interface SpeechRecognitionInstance {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  start(): void;
  stop(): void;
  abort(): void;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
}

function getRecognitionConstructor():
  | (new () => SpeechRecognitionInstance)
  | null {
  if (typeof window === "undefined") return null;
  const candidate = (
    window as unknown as Record<string, unknown>
  ).SpeechRecognition ?? (window as unknown as Record<string, unknown>)
    .webkitSpeechRecognition;
  return typeof candidate === "function"
    ? (candidate as new () => SpeechRecognitionInstance)
    : null;
}

export function createRecognizer(options: {
  language: string;
  continuous: boolean;
  onTranscript: (finalTranscript: string, interimTranscript: string) => void;
  onListening: (listening: boolean) => void;
  onError: (message: string) => void;
}): { start: () => void; stop: () => void; abort: () => void } | null {
  const Constructor = getRecognitionConstructor();
  if (!Constructor) return null;
  const recognition = new Constructor();
  recognition.lang = options.language;
  recognition.interimResults = true;
  recognition.continuous = options.continuous;
  recognition.maxAlternatives = 1;

  let finalTranscript = "";

  recognition.onstart = () => options.onListening(true);
  recognition.onend = () => options.onListening(false);
  recognition.onerror = (event) => {
    if (event.error === "not-allowed") {
      options.onError("Microphone permission was denied.");
    } else if (event.error === "no-speech") {
      options.onError("No speech was heard. Try again.");
    } else if (event.error === "audio-capture") {
      options.onError("No microphone was found.");
    } else {
      options.onError(`Speech error: ${event.error}`);
    }
  };
  recognition.onresult = (event) => {
    let interim = "";
    for (let index = event.results.length - 1; index >= 0; index -= 1) {
      const result = event.results[index];
      if (result.isFinal) {
        finalTranscript += `${result[0]?.transcript ?? ""} `;
      } else {
        interim = result[0]?.transcript ?? "";
      }
    }
    options.onTranscript(finalTranscript.trim(), interim);
  };

  return {
    start: () => {
      try {
        recognition.start();
      } catch {
        // Ignored: the recognition may already be running.
      }
    },
    stop: () => {
      try {
        recognition.stop();
      } catch {
        // Ignored.
      }
    },
    abort: () => {
      try {
        recognition.abort();
      } catch {
        // Ignored.
      }
    },
  };
}

export function getVoices(language: string): SpeechSynthesisVoice[] {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return [];
  const prefix = language.slice(0, 2).toLowerCase();
  return window.speechSynthesis.getVoices().filter((voice) =>
    voice.lang.toLowerCase().startsWith(prefix),
  );
}

export function resolveVoice(
  language: string,
  voiceURI: string,
): SpeechSynthesisVoice | null {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return null;
  const all = window.speechSynthesis.getVoices();
  if (voiceURI) {
    const match = all.find((voice) => voice.voiceURI === voiceURI);
    if (match) return match;
  }
  const prefix = language.slice(0, 2).toLowerCase();
  return (
    all.find((voice) => voice.lang.toLowerCase().startsWith(prefix)) ??
    all[0] ??
    null
  );
}

export function speak(text: string, preferences: VoicePreferences): void {
  if (preferences.muted) return;
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  const trimmed = text.trim();
  if (!trimmed) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(trimmed);
  const voice = resolveVoice(preferences.language, preferences.voiceURI);
  if (voice) utterance.voice = voice;
  utterance.rate = preferences.rate;
  utterance.lang = preferences.language;
  window.speechSynthesis.speak(utterance);
}

export function stopSpeaking(): void {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
}