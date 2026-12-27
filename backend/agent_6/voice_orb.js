/**
 * VoiceOrb - radial waveform visualizer, the signature element of the
 * interview stage.
 *
 * This is NOT decorative animation - it reflects real state:
 *   - "listening": bars are driven by the candidate's actual microphone
 *     input via a Web Audio AnalyserNode. If they speak louder, the orb
 *     visibly reacts.
 *   - "speaking": bars pulse in sync with the TTS utterance's word
 *     boundaries (SpeechSynthesisUtterance.onboundary), since raw audio
 *     data isn't exposed for synthesized speech - this is the closest
 *     honest approximation of "reacting to what's being said."
 *   - "idle" / "complete": a slow, quiet single-breath pulse.
 *
 * Framework-agnostic: works with a plain <canvas> element in vanilla JS
 * (see demo.html) or wrapped in a React component (see VoiceOrb.jsx).
 */

const BAR_COUNT = 48;

export class VoiceOrb {
  /**
   * @param {HTMLCanvasElement} canvas
   * @param {Object} [options]
   * @param {number} [options.size=180] - canvas width/height in CSS pixels
   */
  constructor(canvas, options = {}) {
    this.canvas = canvas;
    this.size = options.size || 180;
    this.dpr = window.devicePixelRatio || 1;

    canvas.width = this.size * this.dpr;
    canvas.height = this.size * this.dpr;
    canvas.style.width = `${this.size}px`;
    canvas.style.height = `${this.size}px`;

    this.ctx = canvas.getContext('2d');
    this.ctx.scale(this.dpr, this.dpr);

    this.state = 'idle'; // idle | speaking | listening
    this.magnitudes = new Array(BAR_COUNT).fill(0.06);
    this.targetMagnitudes = new Array(BAR_COUNT).fill(0.06);

    this._analyser = null;
    this._audioCtx = null;
    this._micStream = null;
    this._rafId = null;
    this._speakingPulsePhase = 0;
    this._colors = { idle: '#5b6178', speaking: '#e8a33d', listening: '#45d6c0' };

    this._loop = this._loop.bind(this);
    this._loop();
  }

  setState(state) {
    this.state = state;
    if (state !== 'listening') this._stopMic();
  }

  /** Call once per TTS word boundary to give the speaking-state pulse a beat. */
  pulseSpeaking() {
    this._speakingPulsePhase = 1;
  }

  /** Start visualizing real microphone input. Requires a fresh getUserMedia grant. */
  async startMic() {
    try {
      this._micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      this._audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      const source = this._audioCtx.createMediaStreamSource(this._micStream);
      this._analyser = this._audioCtx.createAnalyser();
      this._analyser.fftSize = 128;
      this._analyser.smoothingTimeConstant = 0.75;
      source.connect(this._analyser);
    } catch (e) {
      // Mic visualization is a nice-to-have, not required for the pipeline
      // itself (SpeechRecognition still works independently) - fail quietly.
      console.warn('VoiceOrb: mic visualization unavailable', e);
    }
  }

  _stopMic() {
    this._micStream?.getTracks().forEach((t) => t.stop());
    this._audioCtx?.close().catch(() => {});
    this._micStream = null;
    this._audioCtx = null;
    this._analyser = null;
  }

  destroy() {
    if (this._rafId) cancelAnimationFrame(this._rafId);
    this._stopMic();
  }

  _computeTargets() {
    if (this.state === 'listening' && this._analyser) {
      const data = new Uint8Array(this._analyser.frequencyBinCount);
      this._analyser.getByteFrequencyData(data);
      const step = Math.floor(data.length / BAR_COUNT) || 1;
      for (let i = 0; i < BAR_COUNT; i++) {
        const v = data[i * step] / 255;
        this.targetMagnitudes[i] = 0.08 + v * 0.85;
      }
      return;
    }

    if (this.state === 'speaking') {
      this._speakingPulsePhase *= 0.9; // decay after each word-boundary pulse
      const t = performance.now() / 300;
      for (let i = 0; i < BAR_COUNT; i++) {
        const wave = Math.sin(t + i * 0.4) * 0.5 + 0.5;
        this.targetMagnitudes[i] = 0.1 + wave * (0.25 + this._speakingPulsePhase * 0.55);
      }
      return;
    }

    // idle / complete - slow single breath
    const t = performance.now() / 900;
    const breath = Math.sin(t) * 0.5 + 0.5;
    for (let i = 0; i < BAR_COUNT; i++) {
      this.targetMagnitudes[i] = 0.05 + breath * 0.06;
    }
  }

  _loop() {
    this._computeTargets();

    // Ease current magnitudes toward targets for smooth motion.
    for (let i = 0; i < BAR_COUNT; i++) {
      this.magnitudes[i] += (this.targetMagnitudes[i] - this.magnitudes[i]) * 0.35;
    }

    this._draw();
    this._rafId = requestAnimationFrame(this._loop);
  }

  _draw() {
    const { ctx, size } = this;
    const cx = size / 2;
    const cy = size / 2;
    const innerRadius = size * 0.22;
    const maxBarLength = size * 0.24;
    const color = this._colors[this.state] || this._colors.idle;

    ctx.clearRect(0, 0, size, size);

    // core disc
    ctx.beginPath();
    ctx.arc(cx, cy, innerRadius, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(237, 234, 227, 0.05)';
    ctx.fill();
    ctx.lineWidth = 1;
    ctx.strokeStyle = 'rgba(237, 234, 227, 0.12)';
    ctx.stroke();

    // radial bars
    for (let i = 0; i < BAR_COUNT; i++) {
      const angle = (i / BAR_COUNT) * Math.PI * 2 - Math.PI / 2;
      const mag = this.magnitudes[i];
      const barLen = mag * maxBarLength;

      const x1 = cx + Math.cos(angle) * innerRadius;
      const y1 = cy + Math.sin(angle) * innerRadius;
      const x2 = cx + Math.cos(angle) * (innerRadius + barLen);
      const y2 = cy + Math.sin(angle) * (innerRadius + barLen);

      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.5;
      ctx.lineCap = 'round';
      ctx.globalAlpha = 0.55 + mag * 0.45;
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }
}

export default VoiceOrb;