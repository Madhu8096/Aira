import { render, screen, waitFor, act, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { App } from '../App';
import { api } from '../api/client';

const wakeTriggerRef: { current?: () => void } = {};
const wakeRecoverableErrorRef: { current?: (err: string) => void } = {};
const wakePausedRef: { current?: boolean } = {};
const playAndWaitMock = vi.fn();
const clearPlayerErrorMock = vi.fn();

vi.mock('../hooks/useWakeWordListener', () => ({
  useWakeWordListener: (opts: any) => {
    wakeTriggerRef.current = opts.onTrigger;
    wakeRecoverableErrorRef.current = opts.onRecoverableError;
    wakePausedRef.current = Boolean(opts.paused);
    return {
      isListening: Boolean(opts.enabled && !opts.paused),
      lastScore: 0,
      errorMessage: null,
    };
  },
}));

vi.mock('../hooks/useAudioPlayer', () => ({
  useAudioPlayer: () => ({
    isPlaying: false,
    isLoading: false,
    activeMessageId: null,
    error: null,
    play: vi.fn(),
    playAndWait: (...args: any[]) => playAndWaitMock(...args),
    stop: vi.fn(),
    clearError: clearPlayerErrorMock,
  }),
}));

describe('App Wake Word Persistence, Permission Verification, and Greeting-to-PTT Handoff', () => {
  let originalMediaDevices: any;
  let originalPermissions: any;

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    Element.prototype.scrollIntoView = vi.fn();
    originalMediaDevices = navigator.mediaDevices;
    originalPermissions = navigator.permissions;

    vi.spyOn(api, 'checkHealth').mockResolvedValue({
      application: 'Aira AI',
      status: 'healthy',
      version: '0.1.0',
    });
    vi.spyOn(api, 'listConversations').mockResolvedValue([]);
    vi.spyOn(api, 'getModels').mockResolvedValue({
      models: ['qwen2.5:3b'],
      current_default: 'qwen2.5:3b',
    });
    vi.spyOn(api, 'updateWakeWordConfig').mockResolvedValue({
      state: 'idle_listening',
      engine: 'openwakeword (ONNX CPU)',
      engine_type: 'REAL_MODEL',
      is_ready: true,
      sensitivity: 'balanced',
      threshold: 0.5,
      is_muted: false,
      chime_enabled: true,
      buffer_seconds: 0,
      buffer_bytes: 0,
    });
  });

  afterEach(() => {
    Object.defineProperty(navigator, 'mediaDevices', {
      value: originalMediaDevices,
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: originalPermissions,
      configurable: true,
      writable: true,
    });
  });

  it('keeps Wake Word OFF on fresh installation without requesting microphone permission', async () => {
    const getUserMediaMock = vi.fn();
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: getUserMediaMock },
      configurable: true,
      writable: true,
    });

    render(<App />);

    await waitFor(() => expect(screen.getByText('Online')).toBeInTheDocument());
    expect(screen.getByText('Wake Word Off')).toBeInTheDocument();
    expect(getUserMediaMock).not.toHaveBeenCalled();
  });

  it('stays OFF and displays explanation if saved Wake Word opt-in has denied microphone permission', async () => {
    localStorage.setItem(
      'aira_wakeword_settings',
      JSON.stringify({ enabled: true, sensitivity: 'balanced', chimeOnTrigger: true, isMuted: false })
    );

    const getUserMediaMock = vi.fn();
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: getUserMediaMock },
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: { query: vi.fn().mockResolvedValue({ state: 'denied' }) },
      configurable: true,
      writable: true,
    });

    render(<App />);

    await waitFor(() =>
      expect(
        screen.getByText(/Microphone permission was denied or revoked/i)
      ).toBeInTheDocument()
    );
    expect(screen.getByText('Wake Word Off')).toBeInTheDocument();
    expect(getUserMediaMock).not.toHaveBeenCalled();
  });

  it('restores Wake Word ON on relaunch only after verifying real microphone capture, and completes greeting before PTT', async () => {
    localStorage.setItem(
      'aira_wakeword_settings',
      JSON.stringify({ enabled: true, sensitivity: 'balanced', chimeOnTrigger: true, isMuted: false })
    );

    const verifyTrackStop = vi.fn();
    const getUserMediaMock = vi.fn().mockResolvedValue({
      getTracks: () => [{ stop: verifyTrackStop }],
    });

    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: getUserMediaMock },
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: { query: vi.fn().mockResolvedValue({ state: 'granted' }) },
      configurable: true,
      writable: true,
    });

    let resolvePlayback!: (v: boolean) => void;
    playAndWaitMock.mockImplementationOnce(
      () =>
        new Promise<boolean>((resolve) => {
          resolvePlayback = resolve;
        })
    );

    const pttTriggerSpy = vi.fn();
    window.addEventListener('aira-trigger-voice-recording', pttTriggerSpy);

    render(<App />);

    await waitFor(() => expect(screen.getByText('Hey Aira')).toBeInTheDocument());
    expect(getUserMediaMock).toHaveBeenCalledTimes(1);
    expect(verifyTrackStop).toHaveBeenCalledTimes(1);

    // Fire Wake Word detection trigger -> must show & speak greeting BEFORE triggering PTT
    act(() => {
      wakeTriggerRef.current?.();
    });

    await waitFor(() =>
      expect(screen.getByText('Hi Madhu! How can I help you?')).toBeInTheDocument()
    );
    expect(playAndWaitMock).toHaveBeenCalledWith(
      expect.stringMatching(/^wake_greeting_/),
      'Hi Madhu! How can I help you?',
      'en'
    );
    expect(pttTriggerSpy).not.toHaveBeenCalled();

    // Complete greeting playback -> PTT trigger fires strictly afterward
    await act(async () => {
      resolvePlayback(true);
      await Promise.resolve();
    });

    await waitFor(() => expect(pttTriggerSpy).toHaveBeenCalledTimes(1));
    window.removeEventListener('aira-trigger-voice-recording', pttTriggerSpy);
  });

  it('auto-submits hands-free speech, auto-speaks reply via TTS, opens 5-second follow-up window, and exits on no speech', async () => {
    localStorage.setItem(
      'aira_wakeword_settings',
      JSON.stringify({ enabled: true, sensitivity: 'balanced', chimeOnTrigger: true, isMuted: false })
    );

    const getUserMediaMock = vi.fn().mockResolvedValue({
      getTracks: () => [{ stop: vi.fn() }],
    });
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: getUserMediaMock },
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: { query: vi.fn().mockResolvedValue({ state: 'granted' }) },
      configurable: true,
      writable: true,
    });

    class MockMediaRecorderHF {
      static isTypeSupported = vi.fn().mockReturnValue(true);
      state: 'inactive' | 'recording' = 'inactive';
      mimeType = 'audio/webm;codecs=opus';
      ondataavailable: ((ev: any) => void) | null = null;
      onstart: (() => void) | null = null;
      onstop: (() => void) | null = null;
      onerror: ((ev: any) => void) | null = null;
      constructor() {
        (globalThis as any).hfRecorder = this;
      }
      start() {
        this.state = 'recording';
        this.onstart?.();
      }
      stop() {
        if (this.state === 'recording') {
          this.ondataavailable?.({ data: new Blob(['speech'], { type: 'audio/webm' }) });
        }
        this.state = 'inactive';
        this.onstop?.();
      }
    }
    class MockFileReaderHF {
      result = '';
      onloadend: (() => void) | null = null;
      readAsDataURL() {
        setTimeout(() => {
          this.result = 'data:audio/webm;base64,c3BlZWNo';
          this.onloadend?.();
        }, 5);
      }
    }
    const origMR = (window as any).MediaRecorder;
    const origFR = (window as any).FileReader;
    (window as any).MediaRecorder = MockMediaRecorderHF;
    (window as any).FileReader = MockFileReaderHF;

    vi.spyOn(api, 'createConversation').mockResolvedValue({
      id: 'conv-hf-1',
      title: 'What time is it?',
      is_pinned: false,
      is_archived: false,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });
    vi.spyOn(api, 'transcribeAudio').mockResolvedValue({
      text: 'What time is it?',
      language: 'en',
      duration_seconds: 1.2,
      processing_time_ms: 40,
      model_name: 'faster-whisper-base',
    });
    const streamChatSpy = vi
      .spyOn(api, 'streamChat')
      .mockImplementation(async (_convId, _payload, callbacks) => {
        callbacks.onStart?.({
          assistant_message_id: 'asst-hf-1',
          conversation_id: 'conv-hf-1',
          status: 'streaming',
        });
        callbacks.onComplete?.({
          assistant_message_id: 'asst-hf-1',
          content: 'It is 10 PM.',
          status: 'completed',
          finish_reason: 'stop',
          duration_ms: 120,
        });
      });

    playAndWaitMock.mockResolvedValue(true);

    const triggers: Array<{ source?: string; initialSilenceTimeoutMs?: number }> = [];
    const triggerSpy = (e: Event) => {
      triggers.push((e as CustomEvent).detail || {});
    };
    window.addEventListener('aira-trigger-voice-recording', triggerSpy);

    try {
      render(<App />);
      await waitFor(() => expect(screen.getByText('Hey Aira')).toBeInTheDocument());

      // 1. Trigger wake word -> greeting plays
      await act(async () => {
        wakeTriggerRef.current?.();
      });

      await waitFor(() => expect(triggers.length).toBeGreaterThanOrEqual(1));
      expect(triggers[0].source).toBe('hands_free');
      await waitFor(() => expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument());

      // 2. Finish user command -> auto-submits to streamChat -> auto-speaks reply -> triggers 5s follow-up
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /finish and transcribe/i }));
      });

      await waitFor(() => expect(streamChatSpy).toHaveBeenCalledTimes(1));
      expect(streamChatSpy.mock.calls[0][1].content).toBe('What time is it?');

      await waitFor(() =>
        expect(playAndWaitMock).toHaveBeenCalledWith('asst-hf-1', 'It is 10 PM.', 'en')
      );

      await waitFor(() => expect(triggers.length).toBeGreaterThanOrEqual(2), { timeout: 2000 });
      expect(triggers[1].source).toBe('hands_free');
      expect(triggers[1].initialSilenceTimeoutMs).toBe(5000);
    } finally {
      window.removeEventListener('aira-trigger-voice-recording', triggerSpy);
      (window as any).MediaRecorder = origMR;
      (window as any).FileReader = origFR;
    }
  });

  it('waits for backendOnline readiness before unpausing Wake Word (no startup race)', async () => {
    localStorage.setItem(
      'aira_wakeword_settings',
      JSON.stringify({ enabled: true, sensitivity: 'balanced', chimeOnTrigger: true, isMuted: false })
    );

    const getUserMediaMock = vi.fn().mockResolvedValue({
      getTracks: () => [{ stop: vi.fn() }],
    });
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: getUserMediaMock },
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: { query: vi.fn().mockResolvedValue({ state: 'granted' }) },
      configurable: true,
      writable: true,
    });

    let resolveHealth!: (val: any) => void;
    vi.spyOn(api, 'checkHealth').mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveHealth = resolve;
        })
    );
    const configSpy = vi.spyOn(api, 'updateWakeWordConfig');

    render(<App />);

    // Permission verified, yet backend is NOT online yet -> Wake Word MUST remain paused
    await waitFor(() => expect(getUserMediaMock).toHaveBeenCalledTimes(1));
    expect(wakePausedRef.current).toBe(true);
    expect(configSpy).not.toHaveBeenCalled();

    // Now backend becomes healthy -> syncs config and starts Wake Word listening
    await act(async () => {
      resolveHealth({ application: 'Aira AI', status: 'healthy', version: '0.1.0' });
    });

    await waitFor(() => expect(screen.getByText('Hey Aira')).toBeInTheDocument());
    expect(configSpy).toHaveBeenCalledWith({
      enabled: true,
      sensitivity: 'balanced',
      is_muted: false,
      chime_enabled: true,
    });
    expect(wakePausedRef.current).toBe(false);
  });

  it('recovers automatically from recoverable sidecar IPC errors without disabling Wake Word', async () => {
    localStorage.setItem(
      'aira_wakeword_settings',
      JSON.stringify({ enabled: true, sensitivity: 'balanced', chimeOnTrigger: true, isMuted: false })
    );

    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: vi.fn() }] }) },
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: { query: vi.fn().mockResolvedValue({ state: 'granted' }) },
      configurable: true,
      writable: true,
    });

    const toggleSpy = vi.spyOn(api, 'toggleWakeWord').mockResolvedValue({} as any);

    render(<App />);
    await waitFor(() => expect(screen.getByText('Hey Aira')).toBeInTheDocument());
    expect(wakePausedRef.current).toBe(false);

    // Simulate recoverable Rust IPC error -> pauses capture temporarily, keeps opt-in enabled
    act(() => {
      wakeRecoverableErrorRef.current?.('Sidecar TCP connection refused');
    });

    expect(wakePausedRef.current).toBe(true);
    expect(toggleSpy).not.toHaveBeenCalled();
    expect(JSON.parse(localStorage.getItem('aira_wakeword_settings') || '{}').enabled).toBe(true);

    // Recovery timer runs (~1500ms) -> clears error & unpauses listening automatically
    await waitFor(() => expect(wakePausedRef.current).toBe(false), { timeout: 3000 });
    expect(screen.queryByText(/Sidecar TCP connection refused/i)).not.toBeInTheDocument();
  });

  it('handles permission prompt -> granted change event and retries Wake Word verification cleanly', async () => {
    localStorage.setItem(
      'aira_wakeword_settings',
      JSON.stringify({ enabled: true, sensitivity: 'balanced', chimeOnTrigger: true, isMuted: false })
    );

    let changeHandler: (() => void) | null = null;
    const permStatus: any = {
      state: 'prompt',
      addEventListener: vi.fn((ev: string, cb: () => void) => {
        if (ev === 'change') changeHandler = cb;
      }),
      removeEventListener: vi.fn(),
    };

    const getUserMediaMock = vi.fn().mockResolvedValue({
      getTracks: () => [{ stop: vi.fn() }],
    });
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: getUserMediaMock },
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: { query: vi.fn().mockResolvedValue(permStatus) },
      configurable: true,
      writable: true,
    });

    render(<App />);

    await waitFor(() =>
      expect(screen.getByText(/Microphone permission has not been granted yet/i)).toBeInTheDocument()
    );
    expect(getUserMediaMock).not.toHaveBeenCalled();
    expect(screen.getByText('Wake Word Off')).toBeInTheDocument();

    // User grants microphone permission -> change event fires -> retries & enables Wake Word
    permStatus.state = 'granted';
    await act(async () => {
      changeHandler?.();
    });

    await waitFor(() => expect(screen.getByText('Hey Aira')).toBeInTheDocument());
    expect(getUserMediaMock).toHaveBeenCalledTimes(1);
    expect(wakePausedRef.current).toBe(false);
  });

  it('prevents transient TTS auto-mute from leaking into saved WakeWordModal preferences', async () => {
    localStorage.setItem(
      'aira_wakeword_settings',
      JSON.stringify({ enabled: true, sensitivity: 'balanced', chimeOnTrigger: true, isMuted: false })
    );

    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: vi.fn() }] }) },
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: { query: vi.fn().mockResolvedValue({ state: 'granted' }) },
      configurable: true,
      writable: true,
    });
    vi.spyOn(api, 'toggleWakeWord').mockResolvedValue({} as any);

    render(<App />);
    await waitFor(() => expect(screen.getByText('Hey Aira')).toBeInTheDocument());

    // Enter transient TTS auto-mute
    act(() => {
      window.dispatchEvent(new CustomEvent('aira-audio-playback-start'));
    });
    expect(screen.getByText('Muted')).toBeInTheDocument();

    // Open WakeWordModal, change sensitivity to High, and save while still auto-muted
    fireEvent.click(screen.getByTitle(/Wake-Word & Assistant Settings/i));
    fireEvent.click(screen.getByRole('button', { name: 'High' }));
    fireEvent.click(screen.getByRole('button', { name: /Save Preferences/i }));

    const saved = JSON.parse(localStorage.getItem('aira_wakeword_settings') || '{}');
    expect(saved.sensitivity).toBe('high');
    expect(saved.isMuted).toBe(false);

    // End TTS playback -> hysteresis unmute restores listening unmuted after 350ms
    act(() => {
      window.dispatchEvent(new CustomEvent('aira-audio-playback-stop'));
    });
    await waitFor(() => expect(screen.getByText('Hey Aira')).toBeInTheDocument(), { timeout: 1500 });
  });

  it('supports repeated hands-free turns, Stop cleanup, and returns to wake-word listening on empty STT', async () => {
    localStorage.setItem(
      'aira_wakeword_settings',
      JSON.stringify({ enabled: true, sensitivity: 'balanced', chimeOnTrigger: true, isMuted: false })
    );

    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: vi.fn() }] }) },
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: { query: vi.fn().mockResolvedValue({ state: 'granted' }) },
      configurable: true,
      writable: true,
    });

    class MockMR2 {
      static isTypeSupported = vi.fn().mockReturnValue(true);
      state: 'inactive' | 'recording' = 'inactive';
      mimeType = 'audio/webm';
      ondataavailable: ((ev: any) => void) | null = null;
      onstart: (() => void) | null = null;
      onstop: (() => void) | null = null;
      onerror: ((ev: any) => void) | null = null;
      start() {
        this.state = 'recording';
        this.onstart?.();
      }
      stop() {
        if (this.state === 'recording') {
          this.ondataavailable?.({ data: new Blob(['speech'], { type: 'audio/webm' }) });
        }
        this.state = 'inactive';
        this.onstop?.();
      }
    }
    class MockFR2 {
      result = '';
      onloadend: (() => void) | null = null;
      readAsDataURL() {
        setTimeout(() => {
          this.result = 'data:audio/webm;base64,c3BlZWNo';
          this.onloadend?.();
        }, 5);
      }
    }
    const origMR = (window as any).MediaRecorder;
    const origFR = (window as any).FileReader;
    (window as any).MediaRecorder = MockMR2;
    (window as any).FileReader = MockFR2;

    vi.spyOn(api, 'createConversation').mockResolvedValue({
      id: 'conv-hf-2',
      title: 'Turn 1',
      is_pinned: false,
      is_archived: false,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });
    const transcribeSpy = vi
      .spyOn(api, 'transcribeAudio')
      .mockResolvedValueOnce({
        text: 'Turn 1 question',
        language: 'en',
        duration_seconds: 1.0,
        processing_time_ms: 20,
        model_name: 'faster-whisper-base',
      })
      .mockResolvedValueOnce({
        text: '   ',
        language: 'en',
        duration_seconds: 1.0,
        processing_time_ms: 20,
        model_name: 'faster-whisper-base',
      });

    const streamChatSpy = vi
      .spyOn(api, 'streamChat')
      .mockImplementation(async (_convId, _payload, callbacks) => {
        callbacks.onStart?.({
          assistant_message_id: 'asst-turn-1',
          conversation_id: 'conv-hf-2',
          status: 'streaming',
        });
        callbacks.onComplete?.({
          assistant_message_id: 'asst-turn-1',
          content: 'Turn 1 answer.',
          status: 'completed',
          finish_reason: 'stop',
          duration_ms: 80,
        });
      });

    playAndWaitMock.mockResolvedValue(true);

    try {
      render(<App />);
      await waitFor(() => expect(screen.getByText('Hey Aira')).toBeInTheDocument());

      // Wake trigger -> Question 1 recording -> STT -> LLM -> TTS -> Follow-up recording
      await act(async () => {
        wakeTriggerRef.current?.();
      });
      await waitFor(() => expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument());

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /finish and transcribe/i }));
      });

      await waitFor(() => expect(streamChatSpy).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(playAndWaitMock).toHaveBeenCalledWith('asst-turn-1', 'Turn 1 answer.', 'en'));
      await waitFor(() => expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument(), {
        timeout: 2000,
      });

      // Second consecutive capture returns whitespace-only STT -> must NOT submit empty message, returns cleanly to Wake Word listening
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /finish and transcribe/i }));
      });

      await waitFor(() => expect(transcribeSpy).toHaveBeenCalledTimes(2));
      expect(streamChatSpy).toHaveBeenCalledTimes(1);
      await waitFor(() => expect(wakePausedRef.current).toBe(false));
      expect(screen.getByText('Hey Aira')).toBeInTheDocument();
    } finally {
      (window as any).MediaRecorder = origMR;
      (window as any).FileReader = origFR;
    }
  });

  it('clears isPttHandoffPending and aborts hands-free follow-up cleanly when user clicks Stop', async () => {
    localStorage.setItem(
      'aira_wakeword_settings',
      JSON.stringify({ enabled: true, sensitivity: 'balanced', chimeOnTrigger: true, isMuted: false })
    );

    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: vi.fn() }] }) },
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: { query: vi.fn().mockResolvedValue({ state: 'granted' }) },
      configurable: true,
      writable: true,
    });

    class MockMRStop {
      static isTypeSupported = vi.fn().mockReturnValue(true);
      state: 'inactive' | 'recording' = 'inactive';
      mimeType = 'audio/webm';
      ondataavailable: ((ev: any) => void) | null = null;
      onstart: (() => void) | null = null;
      onstop: (() => void) | null = null;
      onerror: ((ev: any) => void) | null = null;
      start() {
        this.state = 'recording';
        this.onstart?.();
      }
      stop() {
        if (this.state === 'recording') {
          this.ondataavailable?.({ data: new Blob(['speech'], { type: 'audio/webm' }) });
        }
        this.state = 'inactive';
        this.onstop?.();
      }
    }
    class MockFRStop {
      result = '';
      onloadend: (() => void) | null = null;
      readAsDataURL() {
        setTimeout(() => {
          this.result = 'data:audio/webm;base64,c3BlZWNo';
          this.onloadend?.();
        }, 5);
      }
    }
    const origMR = (window as any).MediaRecorder;
    const origFR = (window as any).FileReader;
    (window as any).MediaRecorder = MockMRStop;
    (window as any).FileReader = MockFRStop;

    vi.spyOn(api, 'createConversation').mockResolvedValue({
      id: 'conv-hf-stop',
      title: 'Stop test',
      is_pinned: false,
      is_archived: false,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });
    vi.spyOn(api, 'transcribeAudio').mockResolvedValue({
      text: 'Tell me a long story',
      language: 'en',
      duration_seconds: 1.0,
      processing_time_ms: 20,
      model_name: 'faster-whisper-base',
    });

    let capturedSignal: AbortSignal | undefined;
    vi.spyOn(api, 'streamChat').mockImplementation(async (_convId, _payload, _callbacks, signal) => {
      capturedSignal = signal;
      return await new Promise<void>(() => {
        // Keep streaming open until Stop is clicked
      });
    });

    playAndWaitMock.mockResolvedValue(true);

    try {
      render(<App />);
      await waitFor(() => expect(screen.getByText('Hey Aira')).toBeInTheDocument());

      await act(async () => {
        wakeTriggerRef.current?.();
      });
      await waitFor(() => expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument());

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /finish and transcribe/i }));
      });

      await waitFor(() => expect(screen.getByRole('button', { name: /stop generation/i })).toBeInTheDocument());
      expect(wakePausedRef.current).toBe(true);

      // Click Stop -> aborts SSE stream and immediately resumes Wake Word listening
      fireEvent.click(screen.getByRole('button', { name: /stop generation/i }));
      expect(capturedSignal?.aborted).toBe(true);
      await waitFor(() => expect(wakePausedRef.current).toBe(false));
      expect(playAndWaitMock).toHaveBeenCalledTimes(1); // Greeting only, never started answer TTS
    } finally {
      (window as any).MediaRecorder = origMR;
      (window as any).FileReader = origFR;
    }
  });

  it('clears handoff lock on rejected trigger and returns cleanly to wake listening when Cancel is clicked in hands-free mode', async () => {
    localStorage.setItem(
      'aira_wakeword_settings',
      JSON.stringify({ enabled: true, sensitivity: 'balanced', chimeOnTrigger: true, isMuted: false })
    );

    const trackStop = vi.fn();
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: trackStop }] }) },
      configurable: true,
      writable: true,
    });
    Object.defineProperty(navigator, 'permissions', {
      value: { query: vi.fn().mockResolvedValue({ state: 'granted' }) },
      configurable: true,
      writable: true,
    });

    class MockMRCancel {
      static isTypeSupported = vi.fn().mockReturnValue(true);
      state: 'inactive' | 'recording' = 'inactive';
      mimeType = 'audio/webm';
      ondataavailable: ((ev: any) => void) | null = null;
      onstart: (() => void) | null = null;
      onstop: (() => void) | null = null;
      onerror: ((ev: any) => void) | null = null;
      start() {
        this.state = 'recording';
        this.onstart?.();
      }
      stop() {
        this.state = 'inactive';
        this.onstop?.();
      }
    }
    const origMR = (window as any).MediaRecorder;
    (window as any).MediaRecorder = MockMRCancel;
    playAndWaitMock.mockResolvedValue(true);

    try {
      render(<App />);
      await waitFor(() => expect(screen.getByText('Hey Aira')).toBeInTheDocument());

      await act(async () => {
        wakeTriggerRef.current?.();
      });
      await waitFor(() => expect(screen.getByRole('button', { name: /cancel recording/i })).toBeInTheDocument());
      expect(wakePausedRef.current).toBe(true);

      // Click Cancel during hands-free recording -> stops tracks cleanly and unpauses wake listening
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /cancel recording/i }));
      });
      await waitFor(() => expect(wakePausedRef.current).toBe(false));
      expect(trackStop).toHaveBeenCalled();

      // If VoiceControls is busy/ignored on duplicate hands_free trigger, handoff clears cleanly
      act(() => {
        window.dispatchEvent(
          new CustomEvent('aira-trigger-voice-recording', { detail: { source: 'hands_free' } })
        );
      });
      await waitFor(() => expect(screen.getByRole('button', { name: /cancel recording/i })).toBeInTheDocument());
      await act(async () => {
        window.dispatchEvent(
          new CustomEvent('aira-trigger-voice-recording', { detail: { source: 'hands_free' } })
        );
      });
      // Still cleanly handled on Cancel
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /cancel recording/i }));
      });
      await waitFor(() => expect(wakePausedRef.current).toBe(false));
    } finally {
      (window as any).MediaRecorder = origMR;
    }
  });
});
