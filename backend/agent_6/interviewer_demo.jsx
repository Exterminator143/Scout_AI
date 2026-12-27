/**
 * InterviewerDemo - "Interview Stage" — the polished version.
 *
 * Same underlying pipeline as before (useAIInterviewer -> AIInterviewer),
 * now presented with the shared interview-theme design system: a
 * mic-reactive waveform orb, caption-style live transcript, and a real
 * progress sequence. Import interview-theme.css once anywhere in your app
 * (e.g. in your root layout) for this to render correctly.
 */

import React from "react";
import { useAIInterviewer } from "./UseallInterviewer.js";
import VoiceOrb from "./Voice_orb.jsx";
import "./interview-theme.css";

// Normally this comes from Agent 3's InterviewQuestionSet.questions
const SAMPLE_QUESTIONS = [
  { question: "Walk me through how you designed the caching layer in your last backend project.", category: "technical" },
  { question: "Tell me about a time you disagreed with a teammate's technical decision.", category: "behavioral" },
  { question: "You mentioned you haven't worked with Kubernetes directly — how would you approach ramping up on it?", category: "gap_focused" },
];

const STATUS_LABELS = {
  idle: "idle",
  speaking: "AI speaking",
  listening: "Listening",
  complete: "Interview complete",
  error: "Error",
};

export default function InterviewerDemo() {
  const {
    status,
    currentIndex,
    currentQuestion,
    interimText,
    results,
    error,
    pulseKey,
    isSupported,
    start,
    cancel,
  } = useAIInterviewer({ lang: "en-US", rate: 1.0 });

  if (!isSupported) {
    return (
      <div className="stage-root">
        <div className="stage-card unsupported-panel">
          <h2>Voice interview unavailable</h2>
          <p>
            This browser doesn't support the Web Speech API. Try Chrome or
            Edge, or fall back to a text-based interview flow.
          </p>
        </div>
      </div>
    );
  }

  const displayQuestion =
    currentQuestion ||
    (status === "complete"
      ? "That's a wrap — thanks for your answers."
      : "Press Start interview when you're ready — the AI interviewer will ask three questions out loud.");

  return (
    <div className="stage-root">
      <div className="stage-header">
        <div>
          <div className="stage-eyebrow">HireFlow AI — Agent 6</div>
          <div className="stage-title">Interview Stage</div>
        </div>
        <div className="status-pill" data-state={status}>
          <span className="status-dot" />
          <span>{STATUS_LABELS[status] || status}</span>
        </div>
      </div>

      <div className="stage-card">
        <div className="progress-track">
          {SAMPLE_QUESTIONS.map((_, i) => {
            const dotState =
              status === "complete" || i < currentIndex
                ? "done"
                : i === currentIndex
                ? "active"
                : "pending";
            return (
              <div key={i} className="progress-dot" data-state={dotState}>
                {i + 1}
              </div>
            );
          })}
        </div>

        <VoiceOrb state={status === "error" ? "idle" : status} pulseKey={pulseKey} />

        <div className="question-text">
          {status === "error" ? `Something went wrong: ${error?.message}` : displayQuestion}
        </div>

        <div className="transcript-strip">
          {status === "listening" ? (
            interimText ? (
              <>
                {interimText}
                <span className="cursor" />
              </>
            ) : (
              <span className="cursor" />
            )
          ) : (
            <span className="transcript-empty">Live transcript will appear here while you answer.</span>
          )}
        </div>

        <div className="control-bar">
          <button
            className="btn btn-primary"
            onClick={() => start(SAMPLE_QUESTIONS)}
            disabled={status === "speaking" || status === "listening"}
          >
            Start interview
          </button>
          <button className="btn btn-danger" onClick={cancel}>
            Cancel
          </button>
        </div>
      </div>

      {results.length > 0 && (
        <div className="results-panel">
          <div className="results-heading">Captured answers — ready for Agent 5</div>
          {results.map((r, i) => (
            <div className="result-card" key={i}>
              <div className="tag">{r.category || "unspecified"}</div>
              <div className="q">{r.question}</div>
              <div className="a">{r.answer_text || "(no answer captured)"}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}