import { useState, useRef, useCallback, useEffect } from 'react';
import { api, ApiError } from '../api/client';
import { SupportedLanguage, STTResponse } from '../types';

export type VoiceState = 'idle' | 'requesting' | 'recording' | 'transcribing' | 'error';

export interface StartRecordingOptions {
  initialSilenceTimeoutMs?: number;
  onNoSpeechTimeout?: () => void;
}

export interface UseVoiceRecorderOptions {
  language?: SupportedLanguage;
  onTranscriptionSuccess?: (result: STTResponse) => void;
  onTranscriptionError?: (error: string) => void;
  speechThresholdRms?: number;
  trailingSilenceMs?: number;
  autoEndpoint?: boolean;
}

const DEFAULT_SPEECH_THRESHOLD_RMS = 0.015;
const ADAPTIVE_MIN_THRESHOLD_RMS = 0.025;
const ADAPTIVE_MAX_THRESHOLD_RMS = 0.055;
const ADAPTIVE_BASELINE_MULTIPLIER = 2.5;
const DEFAULT_STARTUP_GRACE_MS = 350;
const DEFAULT_SUSTAINED_SPEECH_MS = 150;
const DEFAULT_TRAILING_SILENCE_MS = 1700;

function computeAcRms(
  analyser: AnalyserNode,
  floatBuf: Float32Array<ArrayBuffer>,
  byteBuf: Uint8Array<ArrayBuffer>
): number {
  const len = floatBuf.length;
  if (len === 0) return 0;

  let sum = 0;
  if (typeof analyser.getFloatTimeDomainData === 'function') {
    analyser.getFloatTimeDomainData(floatBuf);
    for (let i = 0; i < len; i++) {
      const s = Number.isFinite(floatBuf[i]) ? floatBuf[i] : 0;
      floatBuf[i] = s;
      sum += s;
    }
    const mean = sum / len;
    let sumSq = 0;
    for (let i = 0; i < len; i++) {
      const centered = floatBuf[i] - mean;
      sumSq += centered * centered;
    }
    return Math.sqrt(sumSq / len);
  }

  if (typeof analyser.getByteTimeDomainData === 'function') {
    analyser.getByteTimeDomainData(byteBuf);
    for (let i = 0; i < len; i++) {
      const s = (byteBuf[i] - 128) / 128;
      floatBuf[i] = s;
      sum += s;
    }
    const mean = sum / len;
    let sumSq = 0;
    for (let i = 0; i < len; i++) {
      const centered = floatBuf[i] - mean;
      sumSq += centered * centered;
    }
    return Math.sqrt(sumSq / len);
  }

  return 0;
}

export function useVoiceRecorder({
  language = 'auto',
  onTranscriptionSuccess,
  onTranscriptionError,
  speechThresholdRms = DEFAULT_SPEECH_THRESHOLD_RMS,
  trailingSilenceMs = DEFAULT_TRAILING_SILENCE_MS,
  autoEndpoint = true,
}: UseVoiceRecorderOptions = {}) {
  const [state, setState] = useState<VoiceState>('idle');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [duration, setDuration] = useState<number>(0);
  const [lastResult, setLastResult] = useState<STTResponse | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<any>(null);
  const isCancelledRef = useRef<boolean>(false);
  const stateRef = useRef<VoiceState>('idle');
  const isStoppingRef = useRef<boolean>(false);
  const isSubmittingRef = useRef<boolean>(false);
  const stopPromiseRef = useRef<Promise<STTResponse | null> | null>(null);

  // AnalyserNode silence auto-endpointing & optional initial no-speech timeout refs
  const vadAudioCtxRef = useRef<AudioContext | null>(null);
  const vadSourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const vadAnalyserRef = useRef<AnalyserNode | null>(null);
  const vadRafRef = useRef<number | null>(null);
  const hasDetectedSpeechRef = useRef<boolean>(false);
  const lastSpeechAtRef = useRef<number | null>(null);
  const initialSilenceTimerRef = useRef<any>(null);
  const activeInitialSilenceMsRef = useRef<number | null>(null);
  const onNoSpeechTimeoutRef = useRef<(() => void) | null>(null);
  const stopRecordingRef = useRef<() => Promise<STTResponse | null>>(async () => null);
  const cancelRecordingRef = useRef<() => void>(() => {});
  const recordingStartedAtRef = useRef<number | null>(null);

  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  // Stop VAD analyser monitor and release Web Audio resources
  const cleanupVadMonitor = useCallback(() => {
    if (initialSilenceTimerRef.current) {
      clearTimeout(initialSilenceTimerRef.current);
      initialSilenceTimerRef.current = null;
    }
    if (vadRafRef.current !== null) {
      try {
        cancelAnimationFrame(vadRafRef.current);
      } catch {
        // ignore cancel error
      }
      vadRafRef.current = null;
    }
    if (vadSourceRef.current) {
      try {
        vadSourceRef.current.disconnect();
      } catch {
        // ignore disconnect error
      }
      vadSourceRef.current = null;
    }
    if (vadAnalyserRef.current) {
      try {
        vadAnalyserRef.current.disconnect();
      } catch {
        // ignore disconnect error
      }
      vadAnalyserRef.current = null;
    }
    if (vadAudioCtxRef.current) {
      const ctx = vadAudioCtxRef.current;
      vadAudioCtxRef.current = null;
      if (ctx.state !== 'closed' && typeof ctx.close === 'function') {
        ctx.close().catch(() => {});
      }
    }
    hasDetectedSpeechRef.current = false;
    lastSpeechAtRef.current = null;
  }, []);

  // Stop hardware tracks immediately
  const releaseMediaStream = useCallback(() => {
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((track) => {
        try {
          track.stop();
        } catch {
          // ignore error on stop
        }
      });
      mediaStreamRef.current = null;
    }
  }, []);

  // Clear timer
  const stopTimer = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  // Detach MediaRecorder listeners cleanly
  const detachRecorderHandlers = useCallback((recorder: MediaRecorder | null) => {
    if (!recorder) return;
    recorder.ondataavailable = null;
    recorder.onstart = null;
    recorder.onstop = null;
    recorder.onerror = null;
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      isCancelledRef.current = true;
      stopTimer();
      cleanupVadMonitor();
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        detachRecorderHandlers(mediaRecorderRef.current);
        try {
          mediaRecorderRef.current.stop();
        } catch {
          // ignore stop error on unmount
        }
      }
      releaseMediaStream();
      audioChunksRef.current = [];
    };
  }, [stopTimer, cleanupVadMonitor, detachRecorderHandlers, releaseMediaStream]);

  // Convert Blob to base64 string without data-URL header
  const blobToBase64 = (blob: Blob): Promise<string> => {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onloadend = () => {
        const dataUrl = typeof reader.result === 'string' ? reader.result : '';
        const commaIdx = dataUrl.indexOf(',');
        const base64 = commaIdx >= 0 ? dataUrl.slice(commaIdx + 1).trim() : '';
        if (!base64) {
          reject(new Error('Captured audio could not be encoded for transcription.'));
          return;
        }
        resolve(base64);
      };
      reader.onerror = () => reject(new Error('Failed to read recorded audio data.'));
      reader.readAsDataURL(blob);
    });
  };

  // Monitor microphone RMS energy via AnalyserNode to auto-stop after trailing silence following speech
  const startVadMonitor = useCallback(
    (stream: MediaStream) => {
      if (!autoEndpoint || typeof window === 'undefined') {
        return;
      }
      const AudioCtxClass = window.AudioContext || (window as any).webkitAudioContext;
      if (!AudioCtxClass || typeof requestAnimationFrame === 'undefined') {
        return;
      }

      cleanupVadMonitor();

      try {
        const ctx = new AudioCtxClass();
        if (typeof ctx.createMediaStreamSource !== 'function' || typeof ctx.createAnalyser !== 'function') {
          if (ctx.state !== 'closed' && typeof ctx.close === 'function') {
            ctx.close().catch(() => {});
          }
          return;
        }

        const source = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 2048;
        source.connect(analyser);

        if (ctx.state === 'suspended' && typeof ctx.resume === 'function') {
          ctx.resume().catch(() => {});
        }

        vadAudioCtxRef.current = ctx;
        vadSourceRef.current = source;
        vadAnalyserRef.current = analyser;
        hasDetectedSpeechRef.current = false;
        lastSpeechAtRef.current = null;

        const floatBuf = new Float32Array(analyser.fftSize);
        const byteBuf = new Uint8Array(analyser.fftSize);
        const vadStartedAt = Date.now();
        let baselineSum = 0;
        let baselineFrames = 0;
        let baselineSettled = false;
        let effectiveThreshold = Math.max(speechThresholdRms, ADAPTIVE_MIN_THRESHOLD_RMS);
        let speechOnsetAt: number | null = null;
        let sustainedFrames = 0;

        const sampleLoop = () => {
          if (isCancelledRef.current || isStoppingRef.current || !vadAnalyserRef.current) {
            return;
          }

          const acRms = computeAcRms(vadAnalyserRef.current, floatBuf, byteBuf);
          const now = Date.now();
          const elapsedMs = now - vadStartedAt;

          // Grace period: allow mic hardware, AGC, and AEC to settle while calibrating ambient floor
          if (elapsedMs < DEFAULT_STARTUP_GRACE_MS) {
            baselineSum += acRms;
            baselineFrames += 1;
            vadRafRef.current = requestAnimationFrame(sampleLoop);
            return;
          }

          if (!baselineSettled) {
            const baselineAcRms = baselineFrames > 0 ? baselineSum / baselineFrames : 0;
            const adaptiveCeiling = Math.min(
              ADAPTIVE_MAX_THRESHOLD_RMS,
              Math.max(ADAPTIVE_MIN_THRESHOLD_RMS, baselineAcRms * ADAPTIVE_BASELINE_MULTIPLIER)
            );
            effectiveThreshold = Math.max(speechThresholdRms, adaptiveCeiling);
            baselineSettled = true;
            console.info('[AiraVoice] VAD startup baseline settled', {
              elapsedMs,
              baselineFrames,
              baselineAcRms: Number(baselineAcRms.toFixed(5)),
              effectiveThreshold: Number(effectiveThreshold.toFixed(5)),
            });
          }

          if (!hasDetectedSpeechRef.current) {
            if (acRms >= effectiveThreshold) {
              if (speechOnsetAt === null) {
                speechOnsetAt = now;
                sustainedFrames = 1;
              } else {
                sustainedFrames += 1;
              }
              if (sustainedFrames >= 2 && now - speechOnsetAt >= DEFAULT_SUSTAINED_SPEECH_MS) {
                hasDetectedSpeechRef.current = true;
                lastSpeechAtRef.current = now;
                if (initialSilenceTimerRef.current) {
                  clearTimeout(initialSilenceTimerRef.current);
                  initialSilenceTimerRef.current = null;
                }
                console.info('[AiraVoice] Sustained speech onset detected', {
                  elapsedMs,
                  sustainedMs: now - speechOnsetAt,
                  sustainedFrames,
                  acRms: Number(acRms.toFixed(5)),
                  effectiveThreshold: Number(effectiveThreshold.toFixed(5)),
                });
              }
            } else {
              speechOnsetAt = null;
              sustainedFrames = 0;
            }
          } else {
            if (acRms >= effectiveThreshold) {
              lastSpeechAtRef.current = now;
            } else if (
              lastSpeechAtRef.current !== null &&
              now - lastSpeechAtRef.current >= trailingSilenceMs
            ) {
              console.info('[AiraVoice] Auto-endpointing on trailing silence', {
                elapsedMs,
                silenceMs: now - lastSpeechAtRef.current,
              });
              cleanupVadMonitor();
              void stopRecordingRef.current();
              return;
            }
          }

          vadRafRef.current = requestAnimationFrame(sampleLoop);
        };

        vadRafRef.current = requestAnimationFrame(sampleLoop);
      } catch {
        cleanupVadMonitor();
      }
    },
    [autoEndpoint, cleanupVadMonitor, speechThresholdRms, trailingSilenceMs]
  );

  // Start recording (requests permission on user gesture or hands-free trigger)
  const startRecording = useCallback(async (options?: StartRecordingOptions): Promise<boolean> => {
    if (
      stateRef.current === 'recording' ||
      stateRef.current === 'transcribing' ||
      isStoppingRef.current ||
      isSubmittingRef.current
    ) {
      return false;
    }

    setErrorMessage(null);
    setDuration(0);
    isCancelledRef.current = false;
    isStoppingRef.current = false;
    isSubmittingRef.current = false;
    stopPromiseRef.current = null;
    audioChunksRef.current = [];
    activeInitialSilenceMsRef.current =
      typeof options?.initialSilenceTimeoutMs === 'number' && options.initialSilenceTimeoutMs > 0
        ? options.initialSilenceTimeoutMs
        : null;
    onNoSpeechTimeoutRef.current = options?.onNoSpeechTimeout ?? null;

    // Stop any active audio playback to avoid acoustic feedback into microphone
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('aira-audio-playback-stop'));
    }

    // Verify mediaDevices support
    if (
      typeof navigator === 'undefined' ||
      !navigator.mediaDevices ||
      !navigator.mediaDevices.getUserMedia
    ) {
      const err = 'Microphone recording is not supported in this environment.';
      setErrorMessage(err);
      stateRef.current = 'error';
      setState('error');
      onTranscriptionError?.(err);
      return false;
    }

    try {
      stateRef.current = 'requesting';
      setState('requesting');
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            channelCount: 1,
            sampleRate: 16000,
            echoCancellation: true,
            noiseSuppression: true,
          },
        });
      } catch (constraintErr: any) {
        if (
          constraintErr?.name === 'NotAllowedError' ||
          constraintErr?.name === 'PermissionDeniedError' ||
          constraintErr?.name === 'NotFoundError' ||
          constraintErr?.name === 'DevicesNotFoundError'
        ) {
          throw constraintErr;
        }
        // Fallback to default device audio profile when hardware rejects explicit 16 kHz / mono constraints
        stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
          },
        });
      }

      // If user cancelled while permission dialog was open
      if (isCancelledRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        stateRef.current = 'idle';
        setState('idle');
        return false;
      }

      mediaStreamRef.current = stream;

      // Determine supported mime type (prefer WebM/Opus for PyAV + Faster-Whisper compatibility)
      let mimeType = '';
      if (typeof MediaRecorder !== 'undefined') {
        const preferredTypes = [
          'audio/webm;codecs=opus',
          'audio/webm',
          'audio/ogg;codecs=opus',
          'audio/mp4',
        ];
        for (const candidate of preferredTypes) {
          if (MediaRecorder.isTypeSupported(candidate)) {
            mimeType = candidate;
            break;
          }
        }
      }

      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);

      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (!isCancelledRef.current && event.data && event.data.size > 0) {
          audioChunksRef.current.push(event.data);
        }
      };

      recorder.onstart = () => {
        recordingStartedAtRef.current = Date.now();
        const primaryTrack = stream.getTracks()[0];
        console.info('[AiraVoice] MediaRecorder started', {
          mimeType: recorder.mimeType || mimeType || 'default',
          trackReadyState: primaryTrack?.readyState ?? 'none',
          trackEnabled: primaryTrack?.enabled ?? false,
          initialSilenceTimeoutMs: activeInitialSilenceMsRef.current,
        });
        stateRef.current = 'recording';
        setState('recording');
        setDuration(0);
        timerRef.current = setInterval(() => {
          setDuration((prev) => prev + 1);
        }, 1000);
        startVadMonitor(stream);

        if (activeInitialSilenceMsRef.current !== null) {
          const timeoutMs = activeInitialSilenceMsRef.current;
          initialSilenceTimerRef.current = setTimeout(() => {
            initialSilenceTimerRef.current = null;
            if (
              !hasDetectedSpeechRef.current &&
              stateRef.current === 'recording' &&
              !isStoppingRef.current &&
              !isSubmittingRef.current
            ) {
              const noSpeechCb = onNoSpeechTimeoutRef.current;
              onNoSpeechTimeoutRef.current = null;
              activeInitialSilenceMsRef.current = null;
              cancelRecordingRef.current();
              noSpeechCb?.();
            }
          }, timeoutMs);
        }
      };

      recorder.onerror = () => {
        stopTimer();
        cleanupVadMonitor();
        detachRecorderHandlers(recorder);
        releaseMediaStream();
        isStoppingRef.current = false;
        isSubmittingRef.current = false;
        stopPromiseRef.current = null;
        const err = 'MediaRecorder encountered an unexpected recording error.';
        setErrorMessage(err);
        stateRef.current = 'error';
        setState('error');
        onTranscriptionError?.(err);
      };

      recorder.start(250); // collect chunks every 250ms
      return true;
    } catch (err: any) {
      stopTimer();
      cleanupVadMonitor();
      releaseMediaStream();
      let userFriendlyMsg = 'Failed to access microphone.';
      if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
        userFriendlyMsg = 'Microphone permission was denied. Please allow microphone access.';
      } else if (err.name === 'NotFoundError' || err.name === 'DevicesNotFoundError') {
        userFriendlyMsg = 'No microphone device was detected on your system.';
      } else if (err.name === 'NotReadableError' || err.name === 'TrackStartError') {
        userFriendlyMsg = 'Microphone is already in use by another application.';
      }
      setErrorMessage(userFriendlyMsg);
      stateRef.current = 'error';
      setState('error');
      onTranscriptionError?.(userFriendlyMsg);
      return false;
    }
  }, [
    cleanupVadMonitor,
    detachRecorderHandlers,
    onTranscriptionError,
    releaseMediaStream,
    startVadMonitor,
    stopTimer,
  ]);

  // Stop recording and process transcription (idempotent across manual Done and VAD auto-stop)
  const stopRecording = useCallback(async (): Promise<STTResponse | null> => {
    if (stopPromiseRef.current) {
      return stopPromiseRef.current;
    }

    const recorder = mediaRecorderRef.current;
    if (
      (stateRef.current !== 'recording' && stateRef.current !== 'requesting') ||
      !recorder
    ) {
      stopTimer();
      cleanupVadMonitor();
      releaseMediaStream();
      if (stateRef.current === 'recording' || stateRef.current === 'requesting') {
        stateRef.current = 'idle';
        setState('idle');
      }
      return null;
    }

    isStoppingRef.current = true;
    stopTimer();
    cleanupVadMonitor();

    const finalizeRecording = async (): Promise<STTResponse | null> => {
      detachRecorderHandlers(recorder);
      releaseMediaStream();

      if (isCancelledRef.current || isSubmittingRef.current) {
        audioChunksRef.current = [];
        if (isCancelledRef.current) {
          stateRef.current = 'idle';
          setState('idle');
        }
        return null;
      }

      const chunks = [...audioChunksRef.current];
      audioChunksRef.current = [];

      if (chunks.length === 0) {
        const err = 'No audio data captured. Please try speaking into the microphone.';
        setErrorMessage(err);
        stateRef.current = 'error';
        setState('error');
        onTranscriptionError?.(err);
        return null;
      }

      const audioBlob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' });
      const captureDurationMs =
        recordingStartedAtRef.current !== null ? Date.now() - recordingStartedAtRef.current : 0;
      recordingStartedAtRef.current = null;
      console.info('[AiraVoice] Recording stopped; submitting to STT', {
        chunkCount: chunks.length,
        blobSizeBytes: audioBlob.size,
        mimeType: audioBlob.type,
        captureDurationMs,
      });

      if (audioBlob.size === 0) {
        const err = 'Captured audio file was empty (0 bytes).';
        setErrorMessage(err);
        stateRef.current = 'error';
        setState('error');
        onTranscriptionError?.(err);
        return null;
      }

      try {
        isSubmittingRef.current = true;
        stateRef.current = 'transcribing';
        setState('transcribing');
        const base64 = await blobToBase64(audioBlob);

        if (isCancelledRef.current) {
          stateRef.current = 'idle';
          setState('idle');
          return null;
        }

        const result = await api.transcribeAudio({
          audio_base64: base64,
          language,
        });

        const trimmedText = (result?.text ?? '').trim();
        if (!trimmedText) {
          const emptyMsg = 'No speech was detected. Please speak clearly and try again.';
          setErrorMessage(emptyMsg);
          stateRef.current = 'error';
          setState('error');
          onTranscriptionError?.(emptyMsg);
          return null;
        }

        setLastResult(result);
        stateRef.current = 'idle';
        setState('idle');
        onTranscriptionSuccess?.(result);
        return result;
      } catch (apiErr: unknown) {
        let err = 'Audio transcription request failed.';
        if (apiErr instanceof ApiError) {
          if (apiErr.status === 429) {
            err = 'Speech engine is busy with another task. Please wait a moment and try again.';
          } else if (apiErr.message && apiErr.message.trim()) {
            err = apiErr.message.trim();
          }
        } else if (apiErr instanceof Error && apiErr.message.trim()) {
          err = apiErr.message.trim();
        } else if (typeof apiErr === 'string' && apiErr.trim()) {
          err = apiErr.trim();
        }
        setErrorMessage(err);
        stateRef.current = 'error';
        setState('error');
        onTranscriptionError?.(err);
        return null;
      }
    };

    const runStop = async (): Promise<STTResponse | null> => {
      try {
        if (recorder.state === 'inactive') {
          // Handle inactive MediaRecorder deterministically without hanging UI
          return await finalizeRecording();
        }

        return await new Promise<STTResponse | null>((resolve) => {
          recorder.onstop = () => {
            void finalizeRecording().then(resolve);
          };

          try {
            recorder.stop();
          } catch {
            void finalizeRecording().then(resolve);
          }
        });
      } finally {
        isStoppingRef.current = false;
        isSubmittingRef.current = false;
        stopPromiseRef.current = null;
      }
    };

    const promise = runStop();
    stopPromiseRef.current = promise;
    return promise;
  }, [
    cleanupVadMonitor,
    detachRecorderHandlers,
    language,
    onTranscriptionError,
    onTranscriptionSuccess,
    releaseMediaStream,
    stopTimer,
  ]);

  useEffect(() => {
    stopRecordingRef.current = stopRecording;
  }, [stopRecording]);

  // Cancel recording and discard buffer without transcribing
  const cancelRecording = useCallback(() => {
    isCancelledRef.current = true;
    isStoppingRef.current = false;
    isSubmittingRef.current = false;
    stopPromiseRef.current = null;
    recordingStartedAtRef.current = null;
    activeInitialSilenceMsRef.current = null;
    onNoSpeechTimeoutRef.current = null;
    stopTimer();
    cleanupVadMonitor();

    const recorder = mediaRecorderRef.current;
    if (recorder) {
      detachRecorderHandlers(recorder);
      if (recorder.state !== 'inactive') {
        try {
          recorder.stop();
        } catch {
          // ignore
        }
      }
    }

    releaseMediaStream();
    audioChunksRef.current = [];
    setDuration(0);
    setErrorMessage(null);
    stateRef.current = 'idle';
    setState('idle');
  }, [cleanupVadMonitor, detachRecorderHandlers, releaseMediaStream, stopTimer]);

  useEffect(() => {
    cancelRecordingRef.current = cancelRecording;
  }, [cancelRecording]);

  const clearError = useCallback(() => {
    setErrorMessage(null);
    if (stateRef.current === 'error') {
      stateRef.current = 'idle';
      setState('idle');
    }
  }, []);

  return {
    state,
    errorMessage,
    duration,
    lastResult,
    startRecording,
    stopRecording,
    cancelRecording,
    clearError,
    isRecording: state === 'recording',
    isTranscribing: state === 'transcribing',
    isRequesting: state === 'requesting',
  };
}
