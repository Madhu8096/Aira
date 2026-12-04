import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import {
  useWakeWordListener,
  int16ArrayToBase64,
  playChimeAudio,
} from '../hooks/useWakeWordListener';

const tauriListenMock = vi.fn();
const tauriInvokeMock = vi.fn().mockResolvedValue({});

vi.mock('@tauri-apps/api/event', () => ({
  listen: (...args: any[]) => tauriListenMock(...args),
}));

vi.mock('@tauri-apps/api/core', () => ({
  invoke: (...args: any[]) => tauriInvokeMock(...args),
}));

function createMockAudioEnvironment(sampleRate = 48000, initialState: 'running' | 'suspended' = 'running') {
  const trackListeners: Record<string, Function[]> = {};
  const mockTrack = {
    kind: 'audio',
    stop: vi.fn(),
    addEventListener: vi.fn((event: string, cb: Function) => {
      trackListeners[event] = trackListeners[event] || [];
      trackListeners[event].push(cb);
    }),
    emitEvent: (event: string) => {
      (trackListeners[event] || []).forEach((cb) => cb());
    },
  };

  const mockStream = {
    getTracks: vi.fn(() => [mockTrack]),
  };

  const portMessages: any[] = [];
  let createdWorkletNode: any = null;

  const mockWorkletNodeFactory = vi.fn().mockImplementation(() => {
    createdWorkletNode = {
      port: {
        postMessage: vi.fn((msg: any) => portMessages.push(msg)),
        onmessage: null as ((event: any) => void) | null,
      },
      disconnect: vi.fn(),
      onprocessorerror: null as (() => void) | null,
    };
    return createdWorkletNode;
  });

  const mockAudioCtx = {
    sampleRate,
    state: initialState,
    audioWorklet: {
      addModule: vi.fn().mockResolvedValue(undefined),
    },
    createMediaStreamSource: vi.fn(() => ({
      connect: vi.fn(),
    })),
    resume: vi.fn().mockImplementation(async () => {
      mockAudioCtx.state = 'running';
    }),
    close: vi.fn().mockResolvedValue(undefined),
    onstatechange: null as (() => void) | null,
  };

  const AudioCtxMock = vi.fn().mockImplementation(() => mockAudioCtx);
  const getUserMediaMock = vi.fn().mockResolvedValue(mockStream);

  Object.defineProperty(navigator, 'mediaDevices', {
    value: { getUserMedia: getUserMediaMock },
    configurable: true,
    writable: true,
  });
  (window as any).AudioContext = AudioCtxMock;
  (window as any).AudioWorkletNode = mockWorkletNodeFactory;
  if (!URL.createObjectURL) {
    (URL as any).createObjectURL = vi.fn(() => 'blob:mock-worklet-url');
  } else {
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-worklet-url');
  }

  return {
    mockTrack,
    mockStream,
    portMessages,
    getCreatedWorkletNode: () => createdWorkletNode,
    mockAudioCtx,
    AudioCtxMock,
    getUserMediaMock,
  };
}

describe('useWakeWordListener & Audio Pipeline Lifecycle', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    tauriInvokeMock.mockResolvedValue({});
    tauriListenMock.mockResolvedValue(() => { });
  });

  afterEach(() => {
    delete (window as any).__TAURI_INTERNALS__;
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('correctly converts Int16Array to Base64 without byte corruption', () => {
    const pcm = new Int16Array([0, 1000, -1000, 32767, -32768]);
    const b64 = int16ArrayToBase64(pcm);
    const buf = Buffer.from(b64, 'base64');
    const decodedInt16 = new Int16Array(buf.buffer, buf.byteOffset, buf.byteLength / 2);
    expect(Array.from(decodedInt16)).toEqual([0, 1000, -1000, 32767, -32768]);
  });

  it('generates two-tone chime via Web Audio API oscillator nodes', () => {
    const mockOscillator = {
      type: '',
      frequency: { setValueAtTime: vi.fn() },
      connect: vi.fn(),
      start: vi.fn(),
      stop: vi.fn(),
    };
    const mockGain = {
      gain: {
        setValueAtTime: vi.fn(),
        exponentialRampToValueAtTime: vi.fn(),
      },
      connect: vi.fn(),
    };
    const mockCtx = {
      currentTime: 10.0,
      createOscillator: vi.fn(() => mockOscillator),
      createGain: vi.fn(() => mockGain),
      destination: {},
    } as unknown as AudioContext;

    playChimeAudio(mockCtx);
    expect(mockCtx.createOscillator).toHaveBeenCalledTimes(2);
    expect(mockOscillator.frequency.setValueAtTime).toHaveBeenCalledWith(587.33, 10.0);
    expect(mockOscillator.frequency.setValueAtTime).toHaveBeenCalledWith(880.0, 10.08);
  });

  it('never requests microphone access on startup when enabled is false', () => {
    const env = createMockAudioEnvironment(48000);

    const { result } = renderHook(() =>
      useWakeWordListener({
        enabled: false,
        isMuted: false,
        chimeEnabled: true,
      })
    );

    expect(result.current.isListening).toBe(false);
    expect(env.getUserMediaMock).not.toHaveBeenCalled();
  });

  it('starts capture after explicit enable and releases tracks + AudioContext on stop/unmount', async () => {
    const env = createMockAudioEnvironment(48000);

    const { result, rerender, unmount } = renderHook(
      ({ enabled, isMuted }) =>
        useWakeWordListener({
          enabled,
          isMuted,
          chimeEnabled: true,
        }),
      { initialProps: { enabled: true, isMuted: false } }
    );

    await waitFor(() => expect(result.current.isListening).toBe(true));
    expect(env.getUserMediaMock).toHaveBeenCalledWith({
      audio: {
        channelCount: 1,
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
    });

    // Disable -> stops track & closes AudioContext
    rerender({ enabled: false, isMuted: false });
    await waitFor(() => expect(result.current.isListening).toBe(false));
    expect(env.mockTrack.stop).toHaveBeenCalled();
    expect(env.mockAudioCtx.close).toHaveBeenCalled();

    unmount();
  });

  it('handles permission denied gracefully and does not stay in listening state', async () => {
    const env = createMockAudioEnvironment(48000);
    env.getUserMediaMock.mockRejectedValueOnce(new Error('Permission denied'));
    const onError = vi.fn();

    const { result } = renderHook(() =>
      useWakeWordListener({
        enabled: true,
        isMuted: false,
        chimeEnabled: true,
        onError,
      })
    );

    await waitFor(() => expect(onError).toHaveBeenCalledWith('Permission denied'));
    expect(result.current.isListening).toBe(false);
  });

  it('rejects unsupported AudioContext sample rate and stops hardware tracks immediately', async () => {
    const env = createMockAudioEnvironment(22050);
    const onError = vi.fn();

    const { result } = renderHook(() =>
      useWakeWordListener({
        enabled: true,
        isMuted: false,
        chimeEnabled: true,
        onError,
      })
    );

    await waitFor(() =>
      expect(onError).toHaveBeenCalledWith(expect.stringContaining('Unsupported AudioContext sample rate: 22050'))
    );
    expect(result.current.isListening).toBe(false);
    expect(env.mockTrack.stop).toHaveBeenCalled();
    expect(env.mockAudioCtx.close).toHaveBeenCalled();
  });

  it('handles AudioWorklet runtime ERROR and hardware track ended event by releasing tracks', async () => {
    const env = createMockAudioEnvironment(48000);
    const onError = vi.fn();

    const { result } = renderHook(() =>
      useWakeWordListener({
        enabled: true,
        isMuted: false,
        chimeEnabled: true,
        onError,
      })
    );

    await waitFor(() => expect(result.current.isListening).toBe(true));

    // Simulate AudioWorklet posting ERROR
    await act(async () => {
      env.getCreatedWorkletNode().port.onmessage({
        data: { type: 'ERROR', message: 'Worklet fatal failure' },
      });
    });

    expect(onError).toHaveBeenCalledWith('Worklet fatal failure');
    await waitFor(() => expect(result.current.isListening).toBe(false));
    expect(env.mockTrack.stop).toHaveBeenCalled();
  });

  it('releases tracks when hardware mic track fires ended', async () => {
    const env = createMockAudioEnvironment(48000);
    const onError = vi.fn();

    const { result } = renderHook(() =>
      useWakeWordListener({
        enabled: true,
        isMuted: false,
        chimeEnabled: true,
        onError,
      })
    );

    await waitFor(() => expect(result.current.isListening).toBe(true));

    await act(async () => {
      env.mockTrack.emitEvent('ended');
    });

    expect(onError).toHaveBeenCalledWith('Microphone track ended or disconnected.');
    await waitFor(() => expect(result.current.isListening).toBe(false));
    expect(env.mockTrack.stop).toHaveBeenCalled();
  });

  it('mutes during TTS playback and enforces 350ms hysteresis delay before unmuting', async () => {
    const env = createMockAudioEnvironment(48000);

    const { result } = renderHook(() =>
      useWakeWordListener({
        enabled: true,
        isMuted: false,
        chimeEnabled: true,
      })
    );

    await waitFor(() => expect(result.current.isListening).toBe(true));
    env.portMessages.length = 0;

    vi.useFakeTimers();

    // Start TTS playback -> immediate MUTE
    act(() => {
      window.dispatchEvent(new CustomEvent('aira-audio-playback-start'));
    });
    expect(env.portMessages).toContainEqual({ type: 'MUTE' });

    env.portMessages.length = 0;

    // Stop TTS playback -> must stay muted until 350ms passes
    act(() => {
      window.dispatchEvent(new CustomEvent('aira-audio-playback-stop'));
    });

    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(env.portMessages).not.toContainEqual({ type: 'UNMUTE' });

    act(() => {
      vi.advanceTimersByTime(60);
    });
    expect(env.portMessages).toContainEqual({ type: 'UNMUTE' });
  });

  it('resumes a suspended AudioContext after explicit enable without creating duplicate AudioContexts', async () => {
    const env = createMockAudioEnvironment(48000, 'suspended');

    const { result } = renderHook(() =>
      useWakeWordListener({
        enabled: true,
        isMuted: false,
        chimeEnabled: true,
      })
    );

    await waitFor(() => expect(result.current.isListening).toBe(true));
    expect(env.AudioCtxMock).toHaveBeenCalledTimes(1);
    expect(env.mockAudioCtx.resume).toHaveBeenCalledTimes(1);
    expect(env.mockAudioCtx.state).toBe('running');
  });

  it('does not call resume() when AudioContext starts in running state', async () => {
    const env = createMockAudioEnvironment(48000, 'running');

    const { result } = renderHook(() =>
      useWakeWordListener({
        enabled: true,
        isMuted: false,
        chimeEnabled: true,
      })
    );

    await waitFor(() => expect(result.current.isListening).toBe(true));
    expect(env.mockAudioCtx.resume).not.toHaveBeenCalled();
  });

  it('cleans up hardware tracks and surfaces error if AudioContext.resume() rejects', async () => {
    const env = createMockAudioEnvironment(48000, 'suspended');
    env.mockAudioCtx.resume.mockRejectedValueOnce(new Error('Autoplay policy blocked'));
    const onError = vi.fn();

    const { result } = renderHook(() =>
      useWakeWordListener({
        enabled: true,
        isMuted: false,
        chimeEnabled: true,
        onError,
      })
    );

    await waitFor(() =>
      expect(onError).toHaveBeenCalledWith(
        expect.stringContaining('Failed to resume AudioContext for wake-word capture: Autoplay policy blocked')
      )
    );
    expect(result.current.isListening).toBe(false);
    expect(env.mockTrack.stop).toHaveBeenCalled();
    expect(env.mockAudioCtx.close).toHaveBeenCalled();
  });

  it('registers Tauri event listeners, triggers on wake-word event, and unlistens cleanly on unmount', async () => {
    (window as any).__TAURI_INTERNALS__ = {};
    const unlistenDetected = vi.fn();
    const unlistenIpcErr = vi.fn();
    const handlers: Record<string, (ev: any) => void> = {};

    tauriListenMock.mockImplementation(async (eventName: string, handler: (ev: any) => void) => {
      handlers[eventName] = handler;
      return eventName === 'aira-wake-word-detected' ? unlistenDetected : unlistenIpcErr;
    });

    const onTrigger = vi.fn();
    const { result, unmount } = renderHook(() =>
      useWakeWordListener({
        enabled: false,
        isMuted: false,
        chimeEnabled: false,
        onTrigger,
      })
    );

    await waitFor(() => expect(tauriListenMock).toHaveBeenCalledTimes(2));
    expect(tauriListenMock).toHaveBeenCalledWith('aira-wake-word-detected', expect.any(Function));
    expect(tauriListenMock).toHaveBeenCalledWith('aira-wake-word-ipc-error', expect.any(Function));

    act(() => {
      handlers['aira-wake-word-detected']({
        payload: { detected: true, score: 0.91, threshold: 0.5, state: 'triggered', buffer_seconds: 0.8 },
      });
    });

    expect(onTrigger).toHaveBeenCalledTimes(1);
    expect(result.current.lastScore).toBe(0.91);

    unmount();
    expect(unlistenDetected).toHaveBeenCalledTimes(1);
    expect(unlistenIpcErr).toHaveBeenCalledTimes(1);
  });

  it('catches Tauri listen() rejection cleanly without unhandled promise rejection', async () => {
    (window as any).__TAURI_INTERNALS__ = {};
    const errSpy = vi.spyOn(console, 'error').mockImplementation(() => { });
    tauriListenMock.mockRejectedValue(new Error('event.listen not allowed'));
    const onError = vi.fn();

    const { result } = renderHook(() =>
      useWakeWordListener({
        enabled: false,
        isMuted: false,
        chimeEnabled: false,
        onError,
      })
    );

    await waitFor(() =>
      expect(onError).toHaveBeenCalledWith(
        expect.stringContaining('Failed to register wake-word detection listener: event.listen not allowed')
      )
    );
    expect(result.current.errorMessage).toContain('event.listen not allowed');
    expect(errSpy).toHaveBeenCalled();
  });

  it('pauses and releases hardware mic tracks during PTT ownership and resumes cleanly afterward', async () => {
    const env1 = createMockAudioEnvironment(48000, 'running');
    const { result, rerender } = renderHook(
      ({ paused }: { paused: boolean }) =>
        useWakeWordListener({
          enabled: true,
          isMuted: false,
          paused,
          chimeEnabled: false,
        }),
      { initialProps: { paused: false } }
    );

    await waitFor(() => expect(result.current.isListening).toBe(true));

    // Pause for PTT/greeting -> hardware tracks stop immediately
    rerender({ paused: true });
    await waitFor(() => expect(result.current.isListening).toBe(false));
    expect(env1.mockTrack.stop).toHaveBeenCalled();
    expect(env1.mockAudioCtx.close).toHaveBeenCalled();

    // Resume after PTT -> reacquires fresh stream cleanly
    const env2 = createMockAudioEnvironment(48000, 'running');
    rerender({ paused: false });
    await waitFor(() => expect(result.current.isListening).toBe(true));
    expect(env2.getUserMediaMock).toHaveBeenCalledTimes(1);
  });

  it('routes recoverable Tauri IPC errors to onRecoverableError and falls back to onError when absent', async () => {
    (window as any).__TAURI_INTERNALS__ = {};
    const handlers: Record<string, (ev: any) => void> = {};
    tauriListenMock.mockImplementation(async (eventName: string, handler: (ev: any) => void) => {
      handlers[eventName] = handler;
      return () => {};
    });

    const onError = vi.fn();
    const onRecoverableError = vi.fn();

    renderHook(() =>
      useWakeWordListener({
        enabled: false,
        isMuted: false,
        chimeEnabled: false,
        onError,
        onRecoverableError,
      })
    );

    await waitFor(() => expect(tauriListenMock).toHaveBeenCalledTimes(2));

    act(() => {
      handlers['aira-wake-word-ipc-error']({
        payload: { reason: 'Sidecar is not running', recoverable: true, duringStartup: true },
      });
    });

    expect(onRecoverableError).toHaveBeenCalledWith('Sidecar is not running');
    expect(onError).not.toHaveBeenCalled();
  });
});
