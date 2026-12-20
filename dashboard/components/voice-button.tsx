"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Mic, Volume2, VolumeX, X } from "lucide-react";
import {
  createRecognizer,
  loadVoicePreferences,
  speechRecognitionSupported,
  speechSynthesisSupported,
  stopSpeaking,
  speak,
  saveVoicePreferences,
  type VoicePreferences,
} from "@/lib/voice";
import { api, jsonBody } from "@/lib/api";

type ChatReply = {
  conversation_id: number;
  reply: string;
  requires_confirmation?: boolean;
};

type Recognizer = { start: () => void; stop: () => void; abort: () => void };

export function VoiceButton() {
  const [preferences, setPreferences] = useState<VoicePreferences | null>(null);
  const [supported, setSupported] = useState(true);
  const [listening, setListening] = useState(false);
  const [transcript, setTranscript] = useState("");
  const [interim, setInterim] = useState("");
  const [reply, setReply] = useState("");
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [needsConfirmation, setNeedsConfirmation] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const recognizerRef = useRef<Recognizer | null>(null);
  const finalTranscriptRef = useRef("");

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const stored = loadVoicePreferences();
      setPreferences(stored);
      setSupported(speechRecognitionSupported() && speechSynthesisSupported());
    }, 0);
    return () => {
      window.clearTimeout(timer);
      recognizerRef.current?.abort();
      stopSpeaking();
    };
  }, []);

  function updatePreferences(next: VoicePreferences) {
    setPreferences(next);
    saveVoicePreferences(next);
  }

  async function sendTranscript(text: string) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<ChatReply>("chat", {
        method: "POST",
        body: jsonBody({
          message: trimmed,
          source: "voice",
          ...(conversationId ? { conversation_id: conversationId } : {}),
        }),
      });
      setConversationId(result.conversation_id);
      setReply(result.reply);
      setNeedsConfirmation(Boolean(result.requires_confirmation));
      setTranscript(trimmed);
      if (preferences && !preferences.muted) speak(result.reply, preferences);
      setOpen(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not reach JARVIS.");
    } finally {
      setBusy(false);
    }
  }

  function startListening() {
    setError("");
    setReply("");
    setNeedsConfirmation(false);
    setTranscript("");
    setInterim("");
    finalTranscriptRef.current = "";
    if (!preferences) return;
    const recognizer = createRecognizer({
      language: preferences.language,
      continuous: false,
      onTranscript: (finalText, interimText) => {
        finalTranscriptRef.current = finalText;
        setTranscript(finalText);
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
    const text = finalTranscriptRef.current;
    recognizerRef.current?.stop();
    if (text.trim()) void sendTranscript(text);
  }

  function toggleListening() {
    if (listening) {
      stopListening();
    } else {
      startListening();
    }
  }

  function confirm() {
    setNeedsConfirmation(false);
    void sendTranscript("yes");
  }

  function toggleMute() {
    if (!preferences) return;
    updatePreferences({ ...preferences, muted: !preferences.muted });
    if (preferences.muted) stopSpeaking();
  }

  const canUse = supported && Boolean(preferences);

  return (
    <>
      <button
        type="button"
        className={`voice-fab${listening ? " is-listening" : ""}`}
        onClick={toggleListening}
        disabled={!canUse || busy}
        aria-label={listening ? "Stop and send" : "Talk to JARVIS"}
        aria-pressed={listening}
      >
        <Mic size={20} />
      </button>
      {open && (
        <div className="voice-popover" role="dialog" aria-label="Voice conversation">
          <div className="voice-popover-head">
            <span>Voice conversation</span>
            <button
              type="button"
              className="button icon-button subtle"
              aria-label="Close voice panel"
              onClick={() => setOpen(false)}
            >
              <X size={14} />
            </button>
          </div>
          {!supported && (
            <p className="voice-popover-note">
              This browser does not support speech. Use Chrome or Edge for voice input and output.
            </p>
          )}
          {(error || busy) && (
            <p className="voice-popover-note">{busy ? "Waiting for JARVIS…" : error}</p>
          )}
          {(transcript || interim) && (
            <div className="voice-popover-line">
              <span className="voice-speaker">You</span>
              <span>{transcript || interim}</span>
            </div>
          )}
          {reply && (
            <div className="voice-popover-line">
              <span className="voice-speaker">JARVIS</span>
              <span>{reply}</span>
            </div>
          )}
          {needsConfirmation && (
            <div className="voice-popover-actions">
              <button type="button" className="button primary" onClick={confirm}>
                Confirm
              </button>
              <button
                type="button"
                className="button subtle"
                onClick={() => setNeedsConfirmation(false)}
              >
                Cancel
              </button>
            </div>
          )}
          <div className="voice-popover-actions">
            <button
              type="button"
              className="button subtle"
              onClick={() => stopSpeaking()}
              disabled={!reply}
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
            <Link className="button subtle" href="/voice" onClick={() => setOpen(false)}>
              Voice settings
            </Link>
          </div>
        </div>
      )}
    </>
  );
}