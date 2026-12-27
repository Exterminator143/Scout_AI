/**
 * Agent 6 - AI Interviewer
 *
 * NOT an LLM-reasoning agent. This is purely a delivery mechanism:
 * it speaks Agent 3's questions aloud (TTS) and captures the candidate's
 * spoken answers as text (STT). It makes zero judgments about question
 * content and zero judgments about answer quality - that split is
 * intentional:
 *
 *   Agent 3 decides WHAT to ask.
 *   Agent 6 (this file) delivers the question and captures the answer.
 *   Agent 5 decides HOW GOOD the answer was.
 *
 * Uses only browser-native APIs - zero cost, zero backend, zero API keys:
 *   - TTS: window.speechSynthesis (SpeechSynthesisUtterance)
 *   - STT: window.SpeechRecognition / window.webkitSpeechRecognition
 *
 * Browser support note: SpeechRecognition is well-supported in Chrome/Edge
 * (Chromium), but NOT in Firefox and only partially in Safari. Always call
 * AIInterviewer.isSupported() before use and show a fallback (e.g. a text
 * input) if it returns false.
 *
 * Output contract: produces objects shaped exactly like Agent 5's
 * QuestionAnswerPair schema (question, answer_text, answer_type: "speech",
 * category), so the output of this file can be sent straight to Agent 5's
 * evaluate_interview() endpoint with no transformation step.
 */

export class AIInterviewer {
  /**
   * @param {Object} options
   * @param {string} [options.lang="en-US"] - BCP-47 language tag for both TTS and STT
   * @param {number} [options.rate=1.0] - TTS speaking rate (0.1 - 10)
   * @param {number} [options.pitch=1.0] - TTS pitch (0 - 2)
   * @param {string} [options.voiceName] - Preferred voice name, if available in the browser
   * @param {number} [options.silenceTimeoutMs=4000] - How long to wait after the
   *   candidate stops speaking before treating the answer as complete
   * @param {number} [options.noSpeechTimeoutMs=10000] - How long to wait for the
   *   candidate to start speaking at all before giving up on this question
   * @param {Object} [options.callbacks] - Optional lifecycle callbacks (see below)
   */
  constructor(options = {}) {
    this.lang = options.lang || "en-US";
    this.rate = options.rate ?? 1.0;
    this.pitch = options.pitch ?? 1.0;
    this.voiceName = options.voiceName || null;
    this.silenceTimeoutMs = options.silenceTimeoutMs ?? 4000;
    this.noSpeechTimeoutMs = options.noSpeechTimeoutMs ?? 10000;

    // Lifecycle callbacks - all optional, all no-ops by default.
    // onQuestionStart(question, index, total)
    // onSpeechBoundary() - fires roughly once per spoken word during TTS;
    //   purely a UI hook (e.g. for syncing a waveform pulse), the pipeline
    //   itself doesn't depend on it.
    // onListeningStart(question, index)
    // onInterimTranscript(partialText, index)
    // onAnswerCaptured(pair, index)
    // onError(error, context)
    // onComplete(results)
    this.callbacks = {
      onQuestionStart: () => {},
      onSpeechBoundary: () => {},
      onListeningStart: () => {},
      onInterimTranscript: () => {},
      onAnswerCaptured: () => {},
      onError: () => {},
      onComplete: () => {},
      ...options.callbacks,
    };

    this._recognition = null;
    this._cancelled = false;
  }

  /** Feature-detect browser support before using this class at all. */
  static isSupported() {
    const hasTTS = typeof window !== "undefined" && "speechSynthesis" in window;
    const SpeechRecognitionCtor =
      typeof window !== "undefined" &&
      (window.SpeechRecognition || window.webkitSpeechRecognition);
    return Boolean(hasTTS && SpeechRecognitionCtor);
  }

  /** Speak a single string aloud. Resolves when speech finishes. */
  speak(text) {
    return new Promise((resolve, reject) => {
      if (!("speechSynthesis" in window)) {
        reject(new Error("SpeechSynthesis not supported in this browser."));
        return;
      }

      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = this.lang;
      utterance.rate = this.rate;
      utterance.pitch = this.pitch;

      if (this.voiceName) {
        const voice = window.speechSynthesis
          .getVoices()
          .find((v) => v.name === this.voiceName);
        if (voice) utterance.voice = voice;
      }

      utterance.onboundary = () => this.callbacks.onSpeechBoundary();
      utterance.onend = () => resolve();
      utterance.onerror = (e) => reject(new Error(`TTS error: ${e.error}`));

      window.speechSynthesis.cancel(); // clear any queued utterances first
      window.speechSynthesis.speak(utterance);
    });
  }

  /**
   * Listen for one spoken answer and resolve with the transcribed text.
   * Resolves with "" (empty string) rather than rejecting if the candidate
   * never speaks - the pipeline should keep moving, not crash, on silence.
   */
  listen(index = 0) {
    return new Promise((resolve) => {
      const SpeechRecognitionCtor =
        window.SpeechRecognition || window.webkitSpeechRecognition;

      if (!SpeechRecognitionCtor) {
        this.callbacks.onError(
          new Error("SpeechRecognition not supported in this browser."),
          "listen"
        );
        resolve("");
        return;
      }

      const recognition = new SpeechRecognitionCtor();
      this._recognition = recognition;
      recognition.lang = this.lang;
      recognition.interimResults = true;
      recognition.continuous = true;

      let finalTranscript = "";
      let silenceTimer = null;
      let noSpeechTimer = null;
      let hasSpokenAtLeastOnce = false;
      let settled = false;

      const cleanup = () => {
        clearTimeout(silenceTimer);
        clearTimeout(noSpeechTimer);
        try {
          recognition.stop();
        } catch (_) {
          /* already stopped */
        }
      };

      const finish = () => {
        if (settled) return;
        settled = true;
        cleanup();
        resolve(finalTranscript.trim());
      };

      // If the candidate never starts speaking at all, give up after noSpeechTimeoutMs.
      noSpeechTimer = setTimeout(() => {
        if (!hasSpokenAtLeastOnce) finish();
      }, this.noSpeechTimeoutMs);

      recognition.onresult = (event) => {
        hasSpokenAtLeastOnce = true;
        clearTimeout(noSpeechTimer);
        clearTimeout(silenceTimer);

        let interim = "";
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const transcript = event.results[i][0].transcript;
          if (event.results[i].isFinal) {
            finalTranscript += transcript + " ";
          } else {
            interim += transcript;
          }
        }

        this.callbacks.onInterimTranscript((finalTranscript + interim).trim(), index);

        // Reset the silence timer every time new speech comes in - the
        // candidate is only "done" once they've been quiet for silenceTimeoutMs.
        silenceTimer = setTimeout(finish, this.silenceTimeoutMs);
      };

      recognition.onerror = (event) => {
        // "no-speech" is expected/benign - just finish with whatever we have.
        if (event.error !== "no-speech") {
          this.callbacks.onError(new Error(`STT error: ${event.error}`), "listen");
        }
        finish();
      };

      recognition.onend = () => {
        if (!settled && !this._cancelled) {
          try {
            recognition.start();
          } catch (e) {
            finish();
          }
        } else {
          finish();
        }
      };

      try {
        recognition.start();
      } catch (e) {
        this.callbacks.onError(e, "listen");
        resolve("");
      }
    });
  }

  /** Stop TTS and STT immediately and abort any in-progress conductInterview() run. */
  cancel() {
    this._cancelled = true;
    window.speechSynthesis?.cancel();
    try {
      this._recognition?.stop();
    } catch (_) {
      /* no-op */
    }
  }

  /**
   * Conduct a full interview: speak each question, listen for the answer,
   * and produce an array of QuestionAnswerPair-shaped objects ready to send
   * straight to Agent 5.
   *
   * @param {Array<{question: string, category?: string}>} questions - typically
   *   Agent 3's InterviewQuestionSet.questions, mapped to {question, category}
   * @returns {Promise<Array<{question: string, answer_text: string, answer_type: "speech", category: string|null}>>}
   */
  async conductInterview(questions) {
    this._cancelled = false;
    const results = [];

    for (let i = 0; i < questions.length; i++) {
      if (this._cancelled) break;

      const { question, category = null } = questions[i];

      this.callbacks.onQuestionStart(question, i, questions.length);

      try {
        await this.speak(question);
      } catch (e) {
        this.callbacks.onError(e, "speak");
      }

      if (this._cancelled) break;

      this.callbacks.onListeningStart(question, i);
      const answerText = await this.listen(i);

      const pair = {
        question,
        answer_text: answerText,
        answer_type: "speech",
        category,
      };

      this.callbacks.onAnswerCaptured(pair, i);
      results.push(pair);
    }

    this.callbacks.onComplete(results);
    return results;
  }
}

export default AIInterviewer;