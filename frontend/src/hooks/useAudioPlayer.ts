import { useState, useRef, useCallback, useEffect } from 'react';
import { api, ApiError } from '../api/client';
import { SupportedLanguage } from '../types';

export interface UseAudioPlayerReturn {
  isPlaying: boolean;
  isLoading: boolean;
  activeMessageId: string | null;
  error: string | null;
  play: (messageId: string, text: string, language?: SupportedLanguage) => Promise<void>;
  playAndWait: (messageId: string, text: string, language?: SupportedLanguage) => Promise<boolean>;
  stop: () => void;
  clearError: () => void;
}

// Convert base64 WAV string directly to ArrayBuffer in volatile memory
function base64ToArrayBuffer(base64: string): ArrayBuffer {
  const binaryString = window.atob(base64);
  const len = binaryString.length;
  const bytes = new Uint8Array(len);
  for (let i = 0; i < len; i++) {
    bytes[i] = binaryString.charCodeAt(i);
  }
  return bytes.buffer;
}

export function useAudioPlayer(): UseAudioPlayerReturn {
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [activeMessageId, setActiveMessageId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const audioContextRef = useRef<AudioContext | null>(null);
  const currentSourceRef = useRef<AudioBufferSourceNode | null>(null);
  const currentMessageIdRef = useRef<string | null>(null);
  const completionResolverRef = useRef<((completed: boolean) => void) | null>(null);

  // Stop currently playing audio and release audio source
  const stop = useCallback(() => {
    if (completionResolverRef.current) {
      const resolve = completionResolverRef.current;
      completionResolverRef.current = null;
      resolve(false);
    }
    if (currentSourceRef.current) {
      try {
        currentSourceRef.current.onended = null;
        currentSourceRef.current.stop();
        currentSourceRef.current.disconnect();
      } catch {
        // Source may already be stopped
      }
      currentSourceRef.current = null;
    }
    currentMessageIdRef.current = null;
    setIsPlaying(false);
    setIsLoading(false);
    setActiveMessageId(null);

    // Notify window that playback stopped (resumes mic if suspended)
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('aira-audio-playback-stop'));
    }
  }, []);

  const clearError = useCallback(() => {
    setError(null);
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      stop();
      if (audioContextRef.current && audioContextRef.current.state !== 'closed') {
        try {
          audioContextRef.current.close();
        } catch {
          // ignore
        }
        audioContextRef.current = null;
      }
    };
  }, [stop]);

  // Play audio for a given message
  const play = useCallback(
    async (messageId: string, text: string, language: SupportedLanguage = 'en') => {
      // If clicking play on the already playing message, treat as toggle stop
      if (currentMessageIdRef.current === messageId && isPlaying) {
        stop();
        return;
      }

      // Stop any other currently playing message
      stop();
      setError(null);
      setIsLoading(true);
      setActiveMessageId(messageId);
      currentMessageIdRef.current = messageId;

      try {
        // Notify window that playback is preparing/starting to prevent mic feedback
        if (typeof window !== 'undefined') {
          window.dispatchEvent(new CustomEvent('aira-audio-playback-start'));
        }

        // 1. Synthesize audio via local TTS backend endpoint
        const response = await api.synthesizeSpeech({
          text,
          language,
        });

        // Check if user stopped while synthesis was in flight
        if (currentMessageIdRef.current !== messageId) {
          return;
        }

        // 2. Decode base64 WAV payload in memory
        const arrayBuffer = base64ToArrayBuffer(response.audio_base64);

        // 3. Initialize or resume AudioContext
        const AudioCtx = window.AudioContext || (window as any).webkitAudioContext;
        if (!AudioCtx) {
          throw new Error('Web Audio API is not supported in this browser.');
        }

        if (!audioContextRef.current || audioContextRef.current.state === 'closed') {
          audioContextRef.current = new AudioCtx();
        }

        const ctx = audioContextRef.current;
        if (ctx.state === 'suspended') {
          await ctx.resume();
        }

        // 4. Decode audio data to AudioBuffer
        const audioBuffer = await ctx.decodeAudioData(arrayBuffer.slice(0));

        // Check cancellation again
        if (currentMessageIdRef.current !== messageId) {
          return;
        }

        // 5. Create audio buffer source and gain node
        const source = ctx.createBufferSource();
        const gainNode = ctx.createGain();
        source.buffer = audioBuffer;

        source.connect(gainNode);
        gainNode.connect(ctx.destination);

        source.onended = () => {
          if (currentMessageIdRef.current === messageId) {
            currentSourceRef.current = null;
            currentMessageIdRef.current = null;
            setIsPlaying(false);
            setActiveMessageId(null);
            if (typeof window !== 'undefined') {
              window.dispatchEvent(new CustomEvent('aira-audio-playback-stop'));
            }
            if (completionResolverRef.current) {
              const resolve = completionResolverRef.current;
              completionResolverRef.current = null;
              resolve(true);
            }
          }
        };

        currentSourceRef.current = source;
        setIsLoading(false);
        setIsPlaying(true);
        source.start(0);
      } catch (err: any) {
        if (currentMessageIdRef.current === messageId) {
          stop();
          const msg =
            err instanceof ApiError && err.status === 429
              ? 'Voice engine is busy with another task. Please wait a moment.'
              : err?.message || 'Failed to synthesize or play audio.';
          setError(msg);
        }
      }
    },
    [isPlaying, stop]
  );

  // Synthesize and play audio, resolving true only when playback completes or false on failure/stop
  const playAndWait = useCallback(
    async (messageId: string, text: string, language: SupportedLanguage = 'en'): Promise<boolean> => {
      stop();
      setError(null);
      setIsLoading(true);
      setActiveMessageId(messageId);
      currentMessageIdRef.current = messageId;

      return await new Promise<boolean>((resolve) => {
        completionResolverRef.current = resolve;

        const failAndResolve = (errMsg?: string) => {
          if (completionResolverRef.current === resolve) {
            completionResolverRef.current = null;
            resolve(false);
          }
          if (currentMessageIdRef.current === messageId) {
            stop();
            if (errMsg) {
              setError(errMsg);
            }
          }
        };

        (async () => {
          try {
            if (typeof window !== 'undefined') {
              window.dispatchEvent(new CustomEvent('aira-audio-playback-start'));
            }

            const response = await api.synthesizeSpeech({ text, language });
            if (currentMessageIdRef.current !== messageId) {
              failAndResolve();
              return;
            }

            const arrayBuffer = base64ToArrayBuffer(response.audio_base64);
            const AudioCtx = window.AudioContext || (window as any).webkitAudioContext;
            if (!AudioCtx) {
              throw new Error('Web Audio API is not supported in this browser.');
            }

            if (!audioContextRef.current || audioContextRef.current.state === 'closed') {
              audioContextRef.current = new AudioCtx();
            }

            const ctx = audioContextRef.current;
            if (ctx.state === 'suspended') {
              await ctx.resume();
            }

            const audioBuffer = await ctx.decodeAudioData(arrayBuffer.slice(0));
            if (currentMessageIdRef.current !== messageId) {
              failAndResolve();
              return;
            }

            const source = ctx.createBufferSource();
            const gainNode = ctx.createGain();
            source.buffer = audioBuffer;
            source.connect(gainNode);
            gainNode.connect(ctx.destination);

            source.onended = () => {
              if (currentMessageIdRef.current === messageId) {
                currentSourceRef.current = null;
                currentMessageIdRef.current = null;
                setIsPlaying(false);
                setActiveMessageId(null);
                if (typeof window !== 'undefined') {
                  window.dispatchEvent(new CustomEvent('aira-audio-playback-stop'));
                }
              }
              if (completionResolverRef.current === resolve) {
                completionResolverRef.current = null;
                resolve(true);
              }
            };

            currentSourceRef.current = source;
            setIsLoading(false);
            setIsPlaying(true);
            source.start(0);
          } catch (err: any) {
            const msg =
              err instanceof ApiError && err.status === 429
                ? 'Voice engine is busy with another task. Please wait a moment.'
                : err?.message || 'Failed to synthesize or play audio.';
            failAndResolve(msg);
          }
        })();
      });
    },
    [stop]
  );

  return {
    isPlaying,
    isLoading,
    activeMessageId,
    error,
    play,
    playAndWait,
    stop,
    clearError,
  };
}
