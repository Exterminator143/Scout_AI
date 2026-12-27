/**
 * React wrapper around voice-orb.js. Keeps the canvas renderer itself
 * framework-agnostic (usable from plain HTML too - see demo.html) while
 * giving React callers a declarative `state` prop.
 */

import React, { useEffect, useRef } from "react";
import { VoiceOrb as VoiceOrbEngine } from "./voice_orb.js";

export default function VoiceOrb({ state = "idle", pulseKey, size = 180 }) {
  const canvasRef = useRef(null);
  const engineRef = useRef(null);

  useEffect(() => {
    if (canvasRef.current) {
      engineRef.current = new VoiceOrbEngine(canvasRef.current, { size });
    }
    return () => engineRef.current?.destroy();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    engineRef.current?.setState(state);
    if (state === "listening") engineRef.current?.startMic();
  }, [state]);

  // Bump `pulseKey` (e.g. on each onSpeechBoundary call) to trigger a pulse.
  useEffect(() => {
    if (pulseKey !== undefined) engineRef.current?.pulseSpeaking();
  }, [pulseKey]);

  return (
    <div className="orb-wrap">
      <div className="orb-glow" data-state={state} />
      <canvas ref={canvasRef} className="orb-canvas" />
    </div>
  );
}