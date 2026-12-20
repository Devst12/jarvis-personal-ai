"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  LoaderCircle,
  Mic,
  Play,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";
import {
  createRecognizer,
  getVoices,
  loadVoicePreferences,
  saveVoicePreferences,
  speechRecognitionSupported,
  speechSynthesisSupported,
  stopSpeaking,
  speak,
  type VoiceMode,
  type VoicePreferences,
} from "@/lib/voice";
import { api, jsonBody } from "@/lib/api";
import {
  EmptyState,
  ErrorState,
  PageHeader,
  Panel,
} from "@/components/ui";

type ChatReply = {
  conversation_id: number;
  reply: string;
  requires_confirmation?: boolean;
};

type SpokenBriefing = {
  briefing_id: number;
  date: string | null;
  script: string;
  estimated_seconds: number;
};

type Turn = {
  role: "user" | "assistant";
  text: string;
  conversationId: number;
  requiresConfirmation?: boolean;
};

export default function VoicePage() {
  const [preferences, setPreferences] = useState<VoicePreferences | null>(null);
  const [supported, setSupported] = useState(true);
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [finalTranscript, setFinalTranscript] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [briefing, setBriefing] = useState<SpokenBriefing | null>(null);
  const [briefingLoading, setBriefingLoading] = useState(false);
  const [briefingError, setBriefingError] = useState("");
  const recognizerRef = useRef<{
    start: () => void;
    stop: () => void;
    abort: () => void;
  } | null>(null);
  const finalTranscriptRef = useRef("");
  const sendingRef = useRef(false);
  const voicesChangedRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const stored = loadVoicePreferences();
      setPreferences(stored);
      setSupported(speechRecognitionSupported() && speechSynthesisSupported());
      const refreshVoices = () => setVoices(getVoices(stored.language));
      setVoices(getVoices(stored.language));
      window.speechSynthesis?.addEventListener("voiceschanged", refreshVoices);
      voicesChangedRef.current = refreshVoices;
    }, 0);
    return () => {
      window.clearTimeout(timer);
      if (voicesChangedRef.current) {
        window.speechSynthesis?.removeEventListener(
          "voiceschanged",
          voicesChangedRef.current,
        );
        voicesChangedRef.current = null;
      }
      recognizerRef.current?.abort();
      stopSpeaking();
    };
  }, []);

  function updatePreferences(next: VoicePreferences) {
    setPreferences(next);
    saveVoicePreferences(next);
  }

  const sendTurn = useCallback(
    async (text: string, overrideConversationId?: number) => {
      const trimmed = text.trim();
      if (!trimmed || sendingRef.current) return;
      sendingRef.current = true;
      setBusy(true);
      setError("");
      setNotice("");
      const conversationId =
        overrideConversationId ?? turns[turns.length - 1]?.conversationId;
      try {
        const result = await api<ChatReply>("chat", {
          method: "POST",
          body: jsonBody({
            message: trimmed,
            source: "voice",
            ...(conversationId ? { conversation_id: conversationId } : {}),
          }),
        });
        setTurns((current) => [
          ...current,
          { role: "user", text: trimmed, conversationId: result.conversation_id },
          {
            role: "assistant",
            text: result.reply,
            conversationId: result.conversation_id,
            requiresConfirmation: Boolean(result.requires_confirmation),
          },
        ]);
        if (preferences && !preferences.muted) speak(result.reply, preferences);
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Could not reach JARVIS.");
      } finally {
        setBusy(false);
        sendingRef.current = false;
      }
    },
    [preferences, turns],
  );

  function startListening() {
    if (!preferences) return;
    setError("");
    setNotice("");
    finalTranscriptRef.current = "";
    setFinalTranscript("");
    setInterim("");
    const recognizer = createRecognizer({
      language: preferences.language,
      continuous: preferences.mode === "toggle",
      onTranscript: (finalText, interimText) => {
        finalTranscriptRef.current = finalText;
        setFinalTranscript(finalText);
        setInterim(interimText);
      },
      onListening: (listening) => setListening(listening),
      onError: (message) => {
        setError(message);
        setListening(false);
      },
    });
    if (!recognizer) {
      setError("This browser does not support voice input. Try Chrome or Edge.");
      return;
    }
    recognizerRef.current = recognizer;
    recognizer.start();
  }

  function stopListening() {
    recognizerRef.current?.stop();
  }

  function handleMicClick() {
    if (listening) {
      stopListening();
    } else {
      startListening();
    }
  }

  useEffect(() => {
    if (listening || sendingRef.current || !finalTranscriptRef.current) return;
    const text = finalTranscriptRef.current.trim();
    if (!text) return;
    finalTranscriptRef.current = "";
    setFinalTranscript("");
    void sendTurn(text);
    // Send once the recognition session ends.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listening]);

  async function playBriefing() {
    setBriefingLoading(true);
    setBriefingError("");
    setNotice("");
    try {
      const result = await api<SpokenBriefing>("briefings/spoken", { method: "POST" });
      setBriefing(result);
      if (preferences && !preferences.muted) speak(result.script, preferences);
      setNotice("Playing the latest briefing.");
    } catch (cause) {
      setBriefingError(
        cause instanceof Error ? cause.message : "Could not build the spoken briefing.",
      );
    } finally {
      setBriefingLoading(false);
    }
  }

  function confirmPending() {
    const pending = [...turns]
      .reverse()
      .find((turn) => turn.role === "assistant" && turn.requiresConfirmation);
    if (pending) void sendTurn("yes", pending.conversationId);
  }

  function cancelPending() {
    setTurns((current) =>
      current.map((turn) =>
        turn.role === "assistant" && turn.requiresConfirmation
          ? { ...turn, requiresConfirmation: false }
          : turn,
      ),
    );
  }

  function changeMode(mode: VoiceMode) {
    if (listening) stopListening();
    if (preferences) updatePreferences({ ...preferences, mode });
  }

  function changeLanguage(language: string) {
    if (preferences) {
      updatePreferences({ ...preferences, language, voiceURI: "" });
      setVoices(getVoices(language));
    }
  }

  function changeRate(rate: number) {
    if (preferences) updatePreferences({ ...preferences, rate });
  }

  function toggleMute() {
    if (!preferences) return;
    updatePreferences({ ...preferences, muted: !preferences.muted });
    if (preferences.muted) stopSpeaking();
  }

  const pendingTurn = [...turns]
    .reverse()
    .find((turn) => turn.role === "assistant" && turn.requiresConfirmation);
  const canUse = supported && Boolean(preferences);

  return (
    <>
      <PageHeader
        title="Voice"
        subtitle="Talk to JARVIS and hear the answer. Input and output use your browser's speech services."
        action={
          <button
            type="button"
            className="button primary"
            onClick={() => void playBriefing()}
            disabled={briefingLoading}
          >
            {briefingLoading ? (
              <LoaderCircle className="spin" size={14} />
            ) : (
              <Play size={14} />
            )}
            {briefingLoading ? "Building…" : "Play briefing"}
          </button>
        }
      />
      {error && <ErrorState message={error} />}
      {notice && <div className="notice">{notice}</div>}
      {briefingError && <ErrorState message={briefingError} />}
      {!supported && (
        <Panel title="Speech is unavailable" subtitle="Use a supported browser">
          <EmptyState
            title="No speech support"
            detail="Chrome and Edge support voice input and output. Enable microphone permission to begin."
          />
        </Panel>
      )}
      {briefing && (
        <Panel title="Spoken briefing" subtitle={`Briefing ${briefing.date ?? ""}`}>
          <p className="voice-script">{briefing.script}</p>
          <div className="voice-meta">
            <span className="badge">~{briefing.estimated_seconds} sec</span>
            <button
              type="button"
              className="button subtle"
              onClick={() => {
                if (preferences && !preferences.muted) speak(briefing.script, preferences);
              }}
            >
              <Volume2 size={14} /> Replay
            </button>
          </div>
        </Panel>
      )}
      <div className="dashboard-grid">
        <div className="stack">
          <Panel
            title="Talk to JARVIS"
            subtitle={listening ? "Listening… click the mic to stop and send." : "Press the mic and ask."}
            action={
              <button
                type="button"
                className={`voice-mic${listening ? " is-listening" : ""}`}
                onClick={handleMicClick}
                disabled={!canUse || busy}
                aria-label={listening ? "Stop listening" : "Start listening"}
                aria-pressed={listening}
              >
                {listening ? <Square size={18} /> : <Mic size={20} />}
              </button>
            }
          >
            <div className="voice-transcript" aria-live="polite">
              <span className="voice-speaker">You</span>
              <span>{interim || finalTranscript || "Your words will appear here."}</span>
            </div>
            {turns.length === 0 ? (
              <EmptyState
                title="No voice conversation yet"
                detail="Ask a question, or try to play your briefing."
              />
            ) : (
              <div className="voice-turns">
                {turns.map((turn, index) => (
                  <div className="voice-turn" key={`${turn.role}-${turn.conversationId}-${index}`}>
                    <div className="voice-speaker">{turn.role === "user" ? "You" : "JARVIS"}</div>
                    <div>{turn.text}</div>
                  </div>
                ))}
              </div>
            )}
            {pendingTurn && (
              <div className="voice-popover-actions">
                <button type="button" className="button primary" onClick={confirmPending}>
                  Confirm
                </button>
                <button type="button" className="button subtle" onClick={cancelPending}>
                  Cancel
                </button>
              </div>
            )}
            <div className="voice-popover-actions">
              <button
                type="button"
                className="button subtle"
                onClick={() => stopSpeaking()}
                disabled={!turns.length}
              >
                <VolumeX size={14} /> Stop speaking
              </button>
              <button
                type="button"
                className="button subtle"
                onClick={toggleMute}
                aria-pressed={preferences?.muted ?? false}
              >
                {preferences?.muted ? <Volume2 size={14} /> : <VolumeX size={14} />}
                {preferences?.muted ? "Unmute" : "Mute"}
              </button>
            </div>
          </Panel>
        </div>
        <div className="stack">
          <Panel title="Voice settings" subtitle="Saved in this browser.">
            <div className="stack">
              <label className="form-field">
                Language
                <select
                  className="select"
                  value={preferences?.language ?? "en-US"}
                  onChange={(event) => changeLanguage(event.target.value)}
                >
                  <option value="en-US">English (US)</option>
                  <option value="ne-NP">Nepali</option>
                </select>
              </label>
              <label className="form-field">
                Voice
                <select
                  className="select"
                  value={preferences?.voiceURI ?? ""}
                  onChange={(event) => {
                    if (preferences) {
                      updatePreferences({ ...preferences, voiceURI: event.target.value });
                    }
                  }}
                >
                  <option value="">Default</option>
                  {voices.map((voice) => (
                    <option key={voice.voiceURI} value={voice.voiceURI}>
                      {voice.name} ({voice.lang})
                    </option>
                  ))}
                </select>
              </label>
              <label className="form-field">
                Speaking rate: {preferences?.rate.toFixed(1) ?? "1.0"}
                <input
                  className="field"
                  type="range"
                  min={0.5}
                  max={2}
                  step={0.1}
                  value={preferences?.rate ?? 1}
                  onChange={(event) => changeRate(Number(event.target.value))}
                />
              </label>
              <div className="form-field">
                Listening mode
                <div className="voice-segmented">
                  <button
                    type="button"
                    className={`button subtle${preferences?.mode === "push" ? " is-active" : ""}`}
                    onClick={() => changeMode("push")}
                  >
                    Push to talk
                  </button>
                  <button
                    type="button"
                    className={`button subtle${preferences?.mode === "toggle" ? " is-active" : ""}`}
                    onClick={() => changeMode("toggle")}
                  >
                    Toggle
                  </button>
                </div>
              </div>
              <label className="toggle-row">
                <span className="list-row-main">
                  <span className="list-row-title">Mute spoken replies</span>
                  <span className="list-row-detail">Hear answers only after unmuting.</span>
                </span>
                <button
                  type="button"
                  className={`toggle${preferences?.muted ? " on" : ""}`}
                  role="switch"
                  aria-checked={Boolean(preferences?.muted)}
                  onClick={toggleMute}
                />
              </label>
            </div>
          </Panel>
          <Panel title="How it works" subtitle="Safety and privacy notes.">
            <div className="row-list">
              <div className="list-row">
                <div className="list-row-main">
                  <div className="list-row-title">Confirmation for actions</div>
                  <div className="list-row-detail">
                    Level 3 and 4 actions are repeated and wait for an explicit yes.
                  </div>
                </div>
                <AlertCircle size={15} color="#e7b76d" />
              </div>
              <div className="list-row">
                <div className="list-row-main">
                  <div className="list-row-title">Local browser speech</div>
                  <div className="list-row-detail">
                    Speech recognition runs in the browser; text is sent to JARVIS as chat.
                  </div>
                </div>
              </div>
            </div>
          </Panel>
          <Link className="article-link" href="/overview">
            Back to overview
          </Link>
        </div>
      </div>
    </>
  );
}