import { useEffect, useRef, useCallback, useState } from 'react';
import { getWakeWordWorkletBlobUrl, WAKE_WORD_WORKLET_NAME, SUPPORTED_SAMPLE_RATES } from '../audio/wakeWordWorklet';
import { api } from '../api/client';
import { WakeWordDetectResponse } from '../types';

const isTauriEnv = () => typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;

export interface UseWakeWordListenerOptions {
  enabled: boolean;
  isMuted: boolean;
  paused?: boolean;
  chimeEnabled: boolean;
  sensitivity?: 'low' | 'balanced' | 'high';
  onTrigger?: () => void;
  onError?: (err: string) => void;
  onRecoverableError?: (err: string) => void;
}

/**
 * High-fidelity two-tone chime via Web Audio API (zero audio file downloads).
 * D5 (587.33 Hz) -> A5 (880.00 Hz) with exponential envelope decay.
 */
export function playChimeAudio(audioCtx?: AudioContext): void {
  try {
    const ctx = audioCtx || new (window.AudioContext || (window as any).webkitAudioContext)();
    const now = ctx.currentTime;

    // Tone 1: 587.33 Hz (D5)
    const osc1 = ctx.createOscillator();
    const gain1 = ctx.createGain();
    osc1.type = 'sine';
    osc1.frequency.setValueAtTime(587.33, now);
    gain1.gain.setValueAtTime(0.12, now);
    gain1.gain.exponentialRampToValueAtTime(0.0001, now + 0.12);
    osc1.connect(gain1);
    gain1.connect(ctx.destination);
    osc1.start(now);
    osc1.stop(now + 0.12);

    // Tone 2: 880.00 Hz (A5)
    const osc2 = ctx.createOscillator();
    const gain2 = ctx.createGain();
    osc2.type = 'sine';
    osc2.frequency.setValueAtTime(880.00, now + 0.08);
    gain2.gain.setValueAtTime(0.15, now + 0.08);
    gain2.gain.exponentialRampToValueAtTime(0.0001, now + 0.28);
    osc2.connect(gain2);
    gain2.connect(ctx.destination);
    osc2.start(now + 0.08);
    osc2.stop(now + 0.28);
  } catch (err) {
    console.warn('Failed to play wake-word chime audio:', err);
  }
}

/**
 * Int16Array to Base64 encoder for transport across IPC boundary.
 */
export function int16ArrayToBase64(pcm: Int16Array): string {
  const u8 = new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength);
  let binary = '';
  const len = u8.byteLength;
  for (let i = 0; i < len; i++) {
    binary += String.fromCharCode(u8[i]);
  }
  return btoa(binary);
}

export function useWakeWordListener({
  enabled,
  isMuted,
  paused = false,
  chimeEnabled,
  sensitivity: _sensitivity = 'balanced',
  onTrigger,
  onError,
  onRecoverableError,
}: UseWakeWordListenerOptions) {
  const [isListening, setIsListening] = useState<boolean>(false);
  const [lastScore, setLastScore] = useState<number>(0.0);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const audioCtxRef = useRef<AudioContext | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const workletNodeRef = useRef<AudioWorkletNode | null>(null);
  const unlistenTauriRef = useRef<(() => void) | null>(null);
  const unlistenIpcErrorRef = useRef<(() => void) | null>(null);
  const hysteresisTimerRef = useRef<any>(null);
  const isAcousticMutedRef = useRef<boolean>(false);
  const isMutedRef = useRef<boolean>(isMuted);
  const chimeEnabledRef = useRef<boolean>(chimeEnabled);
  const onTriggerRef = useRef(onTrigger);
  const onErrorRef = useRef(onError);
  const onRecoverableErrorRef = useRef(onRecoverableError);
  const consecutiveIpcFailuresRef = useRef<number>(0);
  const pipelineGenerationRef = useRef<number>(0);

  useEffect(() => {
    isMutedRef.current = isMuted;
  }, [isMuted]);

  useEffect(() => {
    chimeEnabledRef.current = chimeEnabled;
  }, [chimeEnabled]);

  useEffect(() => {
    onTriggerRef.current = onTrigger;
  }, [onTrigger]);

  useEffect(() => {
    onErrorRef.current = onError;
  }, [onError]);

  useEffect(() => {
    onRecoverableErrorRef.current = onRecoverableError;
  }, [onRecoverableError]);

  // Stop and release media stream hardware tracks immediately
  const releaseMediaStream = useCallback(() => {
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((track) => {
        try {
          track.stop();
        } catch {
          // ignore error on track stop
        }
      });
      mediaStreamRef.current = null;
    }
  }, []);

  // Teardown Web Audio pipeline and flush backend/worklet state
  const stopAudioPipeline = useCallback(async () => {
    pipelineGenerationRef.current += 1;
    const hadActiveResources =
      Boolean(workletNodeRef.current) ||
      Boolean(mediaStreamRef.current) ||
      Boolean(audioCtxRef.current);

    if (hysteresisTimerRef.current) {
      clearTimeout(hysteresisTimerRef.current);
      hysteresisTimerRef.current = null;
    }

    if (workletNodeRef.current) {
      try {
        workletNodeRef.current.port.postMessage({ type: 'MUTE' });
        workletNodeRef.current.disconnect();
      } catch {
        // ignore
      }
      workletNodeRef.current = null;
    }

    releaseMediaStream();

    if (isTauriEnv()) {
      try {
        const { invoke } = await import('@tauri-apps/api/core');
        await invoke('mute_wake_word_stream', { isMuted: true });
      } catch {
        // ignore if already stopped
      }
    }

    if (audioCtxRef.current) {
      try {
        if (audioCtxRef.current.state !== 'closed') {
          await audioCtxRef.current.close();
        }
      } catch {
        // ignore
      }
      audioCtxRef.current = null;
    }

    consecutiveIpcFailuresRef.current = 0;
    setIsListening(false);
    if (hadActiveResources) {
      console.info('[AiraWakeWord] Pipeline stopped and microphone tracks released');
    }
  }, [releaseMediaStream]);

  // Handle detection trigger using stable refs so pipeline never restarts on parent re-render
  const handleTrigger = useCallback(() => {
    if (chimeEnabledRef.current) {
      playChimeAudio(audioCtxRef.current || undefined);
    }
    if (onTriggerRef.current) {
      onTriggerRef.current();
    }
  }, []);

  // Setup Tauri detection and IPC error event listeners
  useEffect(() => {
    let active = true;

    if (isTauriEnv()) {
      import('@tauri-apps/api/event')
        .then(({ listen }) => {
          if (!active) return;

          listen<WakeWordDetectResponse>('aira-wake-word-detected', (event) => {
            if (!active) return;
            const payload = event.payload;
            console.info('[AiraWakeWord] Tauri aira-wake-word-detected event received', {
              detected: Boolean(payload?.detected),
              score: payload?.score ?? 0,
              threshold: payload?.threshold ?? 0.5,
              state: payload?.state ?? 'unknown',
            });
            if (payload && payload.detected) {
              setLastScore(payload.score);
              handleTrigger();
            }
          })
            .then((unlisten) => {
              if (active) {
                if (unlistenTauriRef.current) {
                  unlistenTauriRef.current();
                }
                unlistenTauriRef.current = unlisten;
              } else {
                unlisten();
              }
            })
            .catch((error: any) => {
              if (!active) return;
              const reason = `Failed to register wake-word detection listener: ${error?.message || String(error)}`;
              console.error(reason, error);
              setErrorMessage(reason);
              onErrorRef.current?.(reason);
            });

          listen<{ reason?: string; recoverable?: boolean; duringStartup?: boolean }>(
            'aira-wake-word-ipc-error',
            (event) => {
              if (!active) return;
              const reason = event.payload?.reason || 'Backend wake-word IPC disconnected.';
              const isRecoverable = event.payload?.recoverable !== false;
              console.warn('[AiraWakeWord] Rust wake-word IPC error event', {
                reason,
                recoverable: isRecoverable,
                duringStartup: Boolean(event.payload?.duringStartup),
              });
              setErrorMessage(reason);
              if (isRecoverable && onRecoverableErrorRef.current) {
                onRecoverableErrorRef.current(reason);
              } else {
                onErrorRef.current?.(reason);
              }
              stopAudioPipeline();
            }
          )
            .then((unlisten) => {
              if (active) {
                if (unlistenIpcErrorRef.current) {
                  unlistenIpcErrorRef.current();
                }
                unlistenIpcErrorRef.current = unlisten;
              } else {
                unlisten();
              }
            })
            .catch((error: any) => {
              if (!active) return;
              const reason = `Failed to register wake-word IPC error listener: ${error?.message || String(error)}`;
              console.error(reason, error);
              setErrorMessage(reason);
              onErrorRef.current?.(reason);
            });
        })
        .catch((error: any) => {
          if (!active) return;
          const reason = `Failed to load Tauri event API: ${error?.message || String(error)}`;
          console.error(reason, error);
          setErrorMessage(reason);
          onErrorRef.current?.(reason);
        });
    }

    return () => {
      active = false;
      if (unlistenTauriRef.current) {
        unlistenTauriRef.current();
        unlistenTauriRef.current = null;
      }
      if (unlistenIpcErrorRef.current) {
        unlistenIpcErrorRef.current();
        unlistenIpcErrorRef.current = null;
      }
    };
  }, [handleTrigger, stopAudioPipeline]);

  // Ensure tracks and buffers are released on browser/window unload
  useEffect(() => {
    const handleUnload = () => {
      stopAudioPipeline();
    };
    window.addEventListener('beforeunload', handleUnload);
    window.addEventListener('pagehide', handleUnload);
    return () => {
      window.removeEventListener('beforeunload', handleUnload);
      window.removeEventListener('pagehide', handleUnload);
    };
  }, [stopAudioPipeline]);

  // Acoustic lockout: Mute worklet & clear pending queue during active TTS playback
  useEffect(() => {
    const handlePlaybackStart = () => {
      isAcousticMutedRef.current = true;
      if (hysteresisTimerRef.current) {
        clearTimeout(hysteresisTimerRef.current);
        hysteresisTimerRef.current = null;
      }
      if (workletNodeRef.current) {
        workletNodeRef.current.port.postMessage({ type: 'MUTE' });
      }
      if (isTauriEnv()) {
        import('@tauri-apps/api/core').then(({ invoke }) => {
          invoke('mute_wake_word_stream', { isMuted: true }).catch(() => {});
        });
      }
    };

    const handlePlaybackStop = () => {
      if (hysteresisTimerRef.current) {
        clearTimeout(hysteresisTimerRef.current);
        hysteresisTimerRef.current = null;
      }
      // Preserve 350ms acoustic hysteresis decay delay before resuming wake-word listening
      hysteresisTimerRef.current = setTimeout(() => {
        isAcousticMutedRef.current = false;
        if (!isMutedRef.current && workletNodeRef.current) {
          workletNodeRef.current.port.postMessage({ type: 'UNMUTE' });
        }
        if (isTauriEnv() && !isMutedRef.current) {
          import('@tauri-apps/api/core').then(({ invoke }) => {
            invoke('mute_wake_word_stream', { isMuted: false }).catch(() => {});
          });
        }
        hysteresisTimerRef.current = null;
      }, 350);
    };

    window.addEventListener('aira-audio-playback-start', handlePlaybackStart);
    window.addEventListener('aira-audio-playback-stop', handlePlaybackStop);

    // Immediately stop & release Wake Word hardware mic stream when PTT claims microphone ownership
    const handlePttStart = () => {
      void stopAudioPipeline();
    };
    window.addEventListener('aira-ptt-recording-start', handlePttStart);

    return () => {
      window.removeEventListener('aira-audio-playback-start', handlePlaybackStart);
      window.removeEventListener('aira-audio-playback-stop', handlePlaybackStop);
      window.removeEventListener('aira-ptt-recording-start', handlePttStart);
      if (hysteresisTimerRef.current) {
        clearTimeout(hysteresisTimerRef.current);
        hysteresisTimerRef.current = null;
      }
    };
  }, [stopAudioPipeline]);

  // Sync user mute state changes immediately to AudioWorklet and Rust worker queue
  useEffect(() => {
    const effectiveMute = isMuted || isAcousticMutedRef.current;
    if (workletNodeRef.current) {
      workletNodeRef.current.port.postMessage({ type: effectiveMute ? 'MUTE' : 'UNMUTE' });
    }
    if (isTauriEnv()) {
      import('@tauri-apps/api/core').then(({ invoke }) => {
        invoke('mute_wake_word_stream', { isMuted: effectiveMute }).catch(() => {});
      });
    }
  }, [isMuted]);

  // Main capture lifecycle: only request permission when user explicitly enables wake-word
  // and pause/release hardware tracks whenever PTT or greeting playback holds ownership.
  const activeCaptureEnabled = enabled && !paused;
  useEffect(() => {
    if (!activeCaptureEnabled) {
      stopAudioPipeline();
      return;
    }

    let isCancelled = false;
    const myGen = ++pipelineGenerationRef.current;

    const cleanupLocalResources = async (
      localStream: MediaStream | null,
      localWorklet: AudioWorkletNode | null,
      localAudioCtx: AudioContext | null
    ) => {
      if (localWorklet) {
        try {
          localWorklet.port.postMessage({ type: 'MUTE' });
          localWorklet.disconnect();
        } catch {
          // ignore
        }
      }
      if (localStream) {
        localStream.getTracks().forEach((t) => {
          try {
            t.stop();
          } catch {
            // ignore
          }
        });
      }
      if (localAudioCtx && localAudioCtx.state !== 'closed') {
        try {
          await localAudioCtx.close();
        } catch {
          // ignore
        }
      }
      if (pipelineGenerationRef.current === myGen) {
        if (workletNodeRef.current === localWorklet) workletNodeRef.current = null;
        if (mediaStreamRef.current === localStream) mediaStreamRef.current = null;
        if (audioCtxRef.current === localAudioCtx) audioCtxRef.current = null;
        setIsListening(false);
      }
    };

    const startAudioPipeline = async () => {
      let localStream: MediaStream | null = null;
      let localAudioCtx: AudioContext | null = null;
      let localWorkletNode: AudioWorkletNode | null = null;

      try {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
          throw new Error('Microphone mediaDevices API not supported in this environment.');
        }

        try {
          localStream = await navigator.mediaDevices.getUserMedia({
            audio: {
              channelCount: 1,
              echoCancellation: false,
              noiseSuppression: false,
              autoGainControl: false,
            },
          });
        } catch (constraintErr: any) {
          if (constraintErr?.name === 'OverconstrainedError') {
            localStream = await navigator.mediaDevices.getUserMedia({
              audio: {
                echoCancellation: false,
                noiseSuppression: false,
                autoGainControl: false,
              },
            });
          } else {
            throw constraintErr;
          }
        }

        if (isCancelled || pipelineGenerationRef.current !== myGen) {
          await cleanupLocalResources(localStream, null, null);
          return;
        }

        mediaStreamRef.current = localStream;

        // Release everything cleanly if OS revokes mic or hardware disconnects
        localStream.getTracks().forEach((track) => {
          track.addEventListener?.('ended', () => {
            if (!isCancelled && pipelineGenerationRef.current === myGen) {
              const msg = 'Microphone track ended or disconnected.';
              console.warn('[AiraWakeWord] Hardware microphone track ended');
              setErrorMessage(msg);
              onErrorRef.current?.(msg);
              stopAudioPipeline();
            }
          });
        });

        const AudioCtxClass = window.AudioContext || (window as any).webkitAudioContext;
        if (!AudioCtxClass) {
          throw new Error('Web Audio API is not supported in this environment.');
        }

        localAudioCtx = new AudioCtxClass();
        audioCtxRef.current = localAudioCtx;
        console.info('[AiraWakeWord] AudioContext initialized', {
          sampleRate: localAudioCtx.sampleRate,
          state: localAudioCtx.state,
          muted: isMutedRef.current || isAcousticMutedRef.current,
        });

        localAudioCtx.onstatechange = () => {
          if (
            !isCancelled &&
            pipelineGenerationRef.current === myGen &&
            localAudioCtx?.state === 'running' &&
            workletNodeRef.current
          ) {
            workletNodeRef.current.port.postMessage({ type: 'RESET' });
          }
        };

        if (!SUPPORTED_SAMPLE_RATES[localAudioCtx.sampleRate]) {
          throw new Error(
            `Unsupported AudioContext sample rate: ${localAudioCtx.sampleRate} Hz. Expected 44100, 48000, or 96000 Hz.`
          );
        }

        const workletUrl = getWakeWordWorkletBlobUrl();
        await localAudioCtx.audioWorklet.addModule(workletUrl);

        if (isCancelled || pipelineGenerationRef.current !== myGen) {
          await cleanupLocalResources(localStream, null, localAudioCtx);
          return;
        }

        const micSource = localAudioCtx.createMediaStreamSource(localStream);
        localWorkletNode = new AudioWorkletNode(localAudioCtx, WAKE_WORD_WORKLET_NAME);
        workletNodeRef.current = localWorkletNode;

        localWorkletNode.onprocessorerror = () => {
          if (!isCancelled && pipelineGenerationRef.current === myGen) {
            const msg = 'AudioWorklet processor encountered a fatal runtime error.';
            console.error('[AiraWakeWord] AudioWorklet processor runtime error');
            setErrorMessage(msg);
            onErrorRef.current?.(msg);
            stopAudioPipeline();
          }
        };

        let framesCaptured = 0;
        let framesSent = 0;
        let framesMutedSkipped = 0;
        let lastTelemetryAt = Date.now();

        localWorkletNode.port.onmessage = async (event) => {
          const msg = event.data;
          if (!msg || isCancelled || pipelineGenerationRef.current !== myGen) return;

          if (msg.type === 'FRAME' && msg.pcm) {
            framesCaptured += 1;
            const seqId: number = msg.sequenceId || 0;
            if (isMutedRef.current || isAcousticMutedRef.current) {
              framesMutedSkipped += 1;
              return;
            }
            const pcm: Int16Array = msg.pcm;
            const b64 = int16ArrayToBase64(pcm);

            if (isTauriEnv()) {
              try {
                const { invoke } = await import('@tauri-apps/api/core');
                await invoke('stream_wake_word_chunk', {
                  pcmBase64: b64,
                  sequenceId: seqId,
                });
                consecutiveIpcFailuresRef.current = 0;
                framesSent += 1;
              } catch (err: any) {
                consecutiveIpcFailuresRef.current += 1;
                const errMsg = err?.message || String(err) || 'Wake-word IPC chunk dispatch failed.';
                if (consecutiveIpcFailuresRef.current >= 3) {
                  console.warn('[AiraWakeWord] Repeated stream_wake_word_chunk IPC failure', {
                    consecutiveFailures: consecutiveIpcFailuresRef.current,
                    errMsg,
                  });
                  setErrorMessage(errMsg);
                  if (onRecoverableErrorRef.current) {
                    onRecoverableErrorRef.current(errMsg);
                  } else {
                    onErrorRef.current?.(errMsg);
                  }
                  await stopAudioPipeline();
                  return;
                }
              }
            } else {
              // Web preview dev fallback
              try {
                const res = await api.detectWakeWord(b64);
                consecutiveIpcFailuresRef.current = 0;
                framesSent += 1;
                setLastScore(res.score);
                if (res.detected) {
                  handleTrigger();
                }
              } catch (err: any) {
                consecutiveIpcFailuresRef.current += 1;
                if (consecutiveIpcFailuresRef.current >= 5) {
                  const errMsg = err?.message || 'Wake-word HTTP endpoint unavailable.';
                  console.warn('[AiraWakeWord] Wake-word HTTP fallback unavailable', {
                    consecutiveFailures: consecutiveIpcFailuresRef.current,
                    errMsg,
                  });
                  setErrorMessage(errMsg);
                  if (onRecoverableErrorRef.current) {
                    onRecoverableErrorRef.current(errMsg);
                  } else {
                    onErrorRef.current?.(errMsg);
                  }
                  await stopAudioPipeline();
                  return;
                }
              }
            }

            const nowMs = Date.now();
            if (framesSent === 1 || nowMs - lastTelemetryAt >= 2000) {
              console.info('[AiraWakeWord] PCM frame telemetry', {
                framesCaptured,
                framesSent,
                framesMutedSkipped,
                lastSeqId: seqId,
                consecutiveIpcFailures: consecutiveIpcFailuresRef.current,
              });
              lastTelemetryAt = nowMs;
            }
          } else if (msg.type === 'ERROR') {
            const msgText = msg.message || 'AudioWorklet reported an error.';
            console.error('[AiraWakeWord] AudioWorklet ERROR message', msgText);
            setErrorMessage(msgText);
            onErrorRef.current?.(msgText);
            await stopAudioPipeline();
          }
        };

        // Connect micSource directly to workletNode (never to audioCtx.destination)
        micSource.connect(localWorkletNode);

        if (localAudioCtx.state === 'suspended') {
          try {
            await localAudioCtx.resume();
          } catch (resumeErr: any) {
            throw new Error(
              `Failed to resume AudioContext for wake-word capture: ${resumeErr?.message || String(resumeErr)}`
            );
          }
        }

        if (isCancelled || pipelineGenerationRef.current !== myGen) {
          await cleanupLocalResources(localStream, localWorkletNode, localAudioCtx);
          return;
        }

        const shouldMuteNow = isMutedRef.current || isAcousticMutedRef.current;
        if (shouldMuteNow) {
          localWorkletNode.port.postMessage({ type: 'MUTE' });
        }
        if (isTauriEnv()) {
          const { invoke } = await import('@tauri-apps/api/core');
          await invoke('mute_wake_word_stream', { isMuted: shouldMuteNow }).catch(() => {});
        }

        consecutiveIpcFailuresRef.current = 0;
        setIsListening(true);
        setErrorMessage(null);
        console.info('[AiraWakeWord] AudioWorklet ready; wake-word listening active', {
          sampleRate: localAudioCtx.sampleRate,
          muted: shouldMuteNow,
        });
      } catch (err: any) {
        if (!isCancelled && pipelineGenerationRef.current === myGen) {
          const msg = err?.message || 'Failed to start continuous microphone ingestion.';
          console.warn('[AiraWakeWord] Failed to start audio pipeline:', msg);
          setErrorMessage(msg);
          onErrorRef.current?.(msg);
          await cleanupLocalResources(localStream, localWorkletNode, localAudioCtx);
        } else {
          await cleanupLocalResources(localStream, localWorkletNode, localAudioCtx);
        }
      }
    };

    startAudioPipeline();

    return () => {
      isCancelled = true;
      stopAudioPipeline();
    };
  }, [activeCaptureEnabled, stopAudioPipeline, handleTrigger]);

  return {
    isListening,
    lastScore,
    errorMessage,
  };
}
