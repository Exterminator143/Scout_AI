/**
 * useAIInterviewer - React hook wrapper around AIInterviewer (Agent 6).
 *
 * Keeps the same separation of concerns as the underlying engine: this hook
 * has no knowledge of question content (Agent 3's job) or answer scoring
 * (Agent 5's job) - it only exposes state and controls for the speak/listen
 * pipeline itself.
 *
 * Usage:
 *   const {
 *     status, currentIndex, interimText, results, isSupported,
 *     start, cancel,
 *   } = useAIInterviewer(questions);
 *
 *   // questions: [{ question: "...", category: "technical" }, ...]
 *   //   (map directly from Agent 3's InterviewQuestionSet.questions)
 *
 *   // results (once status === "complete"):
 *   //   [{ question, answer_text, answer_type: "speech", category }, ...]
 *   //   -> shaped exactly like Agent 5's QuestionAnswerPair, send as-is.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { AIInterviewer } from "./AI_interviewer.js";

export function useAIInterviewer(options = {}) {
  const [status, setStatus] = useState("idle"); // idle | speaking | listening | complete | error
  const [currentIndex, setCurrentIndex] = useState(-1);
  const [currentQuestion, setCurrentQuestion] = useState(null);
  const [interimText, setInterimText] = useState("");
  const [results, setResults] = useState([]);
  const [error, setError] = useState(null);
  const [pulseKey, setPulseKey] = useState(0); // bump on each TTS word boundary, for orb sync

  const interviewerRef = useRef(null);
  const isSupported = typeof window !== "undefined" && AIInterviewer.isSupported();

  useEffect(() => {
    interviewerRef.current = new AIInterviewer({
      ...options,
      callbacks: {
        onQuestionStart: (question, index) => {
          setStatus("speaking");
          setCurrentIndex(index);
          setCurrentQuestion(question);
          setInterimText("");
        },
        onSpeechBoundary: () => {
          setPulseKey((k) => k + 1);
        },
        onListeningStart: () => {
          setStatus("listening");
        },
        onInterimTranscript: (text) => {
          setInterimText(text);
        },
        onAnswerCaptured: (pair) => {
          setResults((prev) => [...prev, pair]);
        },
        onError: (err) => {
          setError(err);
        },
        onComplete: () => {
          setStatus("complete");
          setCurrentIndex(-1);
          setCurrentQuestion(null);
        },
      },
    });

    return () => {
      interviewerRef.current?.cancel();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const start = useCallback(async (questions) => {
    if (!interviewerRef.current) return;
    setResults([]);
    setError(null);
    setStatus("speaking");
    await interviewerRef.current.conductInterview(questions);
  }, []);

  const cancel = useCallback(() => {
    interviewerRef.current?.cancel();
    setStatus("idle");
  }, []);

  return {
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
  };
}

export default useAIInterviewer;