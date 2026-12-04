import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { VoiceControls } from '../components/VoiceControls';
import { ChatInput } from '../components/ChatInput';
import { api } from '../api/client';

// Mock MediaStream & Track
class MockMediaStreamTrack {
  kind = 'audio';
  enabled = true;
  stop = vi.fn();
}

class MockMediaStream {
  tracks: MockMediaStreamTrack[];
  constructor() {
    this.tracks = [new MockMediaStreamTrack()];
  }
  getTracks() {
    return this.tracks;
  }
}

// Mock MediaRecorder
class MockMediaRecorder {
  static isTypeSupported = vi.fn().mockReturnValue(true);
  state: 'inactive' | 'recording' | 'paused' = 'inactive';
  stream: MockMediaStream;
  mimeType = 'audio/webm';
  ondataavailable: ((event: any) => void) | null = null;
  onstart: (() => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: ((event: any) => void) | null = null;

  constructor(stream: MockMediaStream) {
    this.stream = stream;
    (globalThis as any).lastMediaRecorderInstance = this;
  }

  start(_timeslice?: number) {
    this.state = 'recording';
    this.onstart?.();
  }

  stop() {
    if (this.state === 'recording') {
      this.ondataavailable?.({
        data: new Blob(['audio-data-sample'], { type: 'audio/webm' }),
      });
    }
    this.state = 'inactive';
    this.onstop?.();
  }
}

describe('Voice Push-to-Talk (PTT) UI & Audio Lifecycle', () => {
  let originalMediaDevices: any;
  let originalMediaRecorder: any;
  let originalFileReader: any;
  let mockGetUserMedia: any;

  beforeEach(() => {
    vi.restoreAllMocks();
    originalMediaDevices = navigator.mediaDevices;
    originalMediaRecorder = (window as any).MediaRecorder;
    originalFileReader = (window as any).FileReader;

    mockGetUserMedia = vi.fn().mockResolvedValue(new MockMediaStream());

    Object.defineProperty(navigator, 'mediaDevices', {
      value: {
        getUserMedia: mockGetUserMedia,
      },
      writable: true,
      configurable: true,
    });

    (window as any).MediaRecorder = MockMediaRecorder;

    // Mock FileReader for jsdom
    class MockFileReader {
      result: string = '';
      onloadend: (() => void) | null = null;
      onerror: (() => void) | null = null;

      readAsDataURL(_blob: Blob) {
        setTimeout(() => {
          this.result = 'data:audio/webm;base64,YXVkaW8tZGF0YS1zYW1wbGU=';
          this.onloadend?.();
        }, 10);
      }
    }
    (window as any).FileReader = MockFileReader;
  });

  afterEach(() => {
    Object.defineProperty(navigator, 'mediaDevices', {
      value: originalMediaDevices,
      writable: true,
      configurable: true,
    });
    (window as any).MediaRecorder = originalMediaRecorder;
    (window as any).FileReader = originalFileReader;
  });

  it('renders Push-to-Talk button in idle state and does NOT request microphone on mount', () => {
    const onTranscript = vi.fn();
    render(<VoiceControls onTranscript={onTranscript} />);

    const pttBtn = screen.getByRole('button', { name: /push to talk/i });
    expect(pttBtn).toBeInTheDocument();
    expect(screen.getByLabelText(/voice language/i)).toBeInTheDocument();

    // Verify microphone was not requested automatically
    expect(mockGetUserMedia).not.toHaveBeenCalled();
  });

  it('handles microphone permission denied gracefully with user-friendly error message', async () => {
    const permissionError = new Error('Permission denied');
    permissionError.name = 'NotAllowedError';
    mockGetUserMedia.mockRejectedValueOnce(permissionError);

    render(<VoiceControls onTranscript={vi.fn()} />);

    const pttBtn = screen.getByRole('button', { name: /push to talk/i });
    await act(async () => {
      fireEvent.click(pttBtn);
    });

    await waitFor(() => {
      expect(
        screen.getByText(/Microphone permission was denied. Please allow microphone access./i)
      ).toBeInTheDocument();
    });

    // Dismiss error
    const closeBtn = screen.getByLabelText(/dismiss error/i);
    fireEvent.click(closeBtn);

    expect(
      screen.queryByText(/Microphone permission was denied. Please allow microphone access./i)
    ).not.toBeInTheDocument();
  });

  it('handles missing microphone device error', async () => {
    const notFoundError = new Error('No mic device found');
    notFoundError.name = 'NotFoundError';
    mockGetUserMedia.mockRejectedValueOnce(notFoundError);

    render(<VoiceControls onTranscript={vi.fn()} />);

    const pttBtn = screen.getByRole('button', { name: /push to talk/i });
    await act(async () => {
      fireEvent.click(pttBtn);
    });

    await waitFor(() => {
      expect(
        screen.getByText(/No microphone device was detected on your system./i)
      ).toBeInTheDocument();
    });
  });

  it('starts recording on click, displays listening indicator, and stops/releases tracks on Cancel', async () => {
    const mockStream = new MockMediaStream();
    mockGetUserMedia.mockResolvedValueOnce(mockStream);
    const transcribeSpy = vi.spyOn(api, 'transcribeAudio');

    render(<VoiceControls onTranscript={vi.fn()} />);

    const pttBtn = screen.getByRole('button', { name: /push to talk/i });
    await act(async () => {
      fireEvent.click(pttBtn);
    });

    // Verify recording bar is active
    await waitFor(() => {
      expect(screen.getByText(/listening.../i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /cancel recording/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument();
    });

    // Click Cancel
    const cancelBtn = screen.getByRole('button', { name: /cancel recording/i });
    await act(async () => {
      fireEvent.click(cancelBtn);
    });

    // Verify stream tracks were stopped (hardware mic released)
    expect(mockStream.tracks[0].stop).toHaveBeenCalled();

    // Verify no transcription API call was made
    expect(transcribeSpy).not.toHaveBeenCalled();

    // Verify UI returned to idle
    expect(screen.queryByText(/listening.../i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /push to talk/i })).toBeInTheDocument();
  });

  it('completes recording, calls transcribe API, and delivers transcript to handler', async () => {
    const mockStream = new MockMediaStream();
    mockGetUserMedia.mockResolvedValueOnce(mockStream);
    const onTranscript = vi.fn();

    const mockResponse = {
      text: 'Hello Aira, what is the weather today?',
      language: 'en',
      duration_seconds: 2.5,
      processing_time_ms: 12.4,
      model_name: 'mock-whisper-v1',
      confidence: 0.98,
    };

    const transcribeSpy = vi
      .spyOn(api, 'transcribeAudio')
      .mockResolvedValueOnce(mockResponse);

    render(<VoiceControls onTranscript={onTranscript} />);

    // Select English language
    const langSelect = screen.getByLabelText(/voice language/i);
    fireEvent.change(langSelect, { target: { value: 'en' } });

    // Start recording
    const pttBtn = screen.getByRole('button', { name: /push to talk/i });
    await act(async () => {
      fireEvent.click(pttBtn);
    });

    await waitFor(() => {
      expect(screen.getByText(/listening.../i)).toBeInTheDocument();
    });

    // Click Done to finish recording
    const doneBtn = screen.getByRole('button', { name: /finish and transcribe/i });
    await act(async () => {
      fireEvent.click(doneBtn);
    });

    // Verify API called with base64 audio and selected language
    await waitFor(() => {
      expect(transcribeSpy).toHaveBeenCalledWith({
        audio_base64: 'YXVkaW8tZGF0YS1zYW1wbGU=',
        language: 'en',
      });
    });

    // Verify callback received transcript
    expect(onTranscript).toHaveBeenCalledWith('Hello Aira, what is the weather today?');

    // Verify hardware microphone tracks released
    expect(mockStream.tracks[0].stop).toHaveBeenCalled();

    // Verify badge displayed
    await waitFor(() => {
      expect(screen.getByText(/Transcribed \(mock-whisper-v1, 2.5s\)/i)).toBeInTheDocument();
    });
  });

  it('handles API failure during transcription and surfaces error message', async () => {
    mockGetUserMedia.mockResolvedValueOnce(new MockMediaStream());

    vi.spyOn(api, 'transcribeAudio').mockRejectedValueOnce(
      new Error('FastAPI sidecar returned 500 internal error')
    );

    render(<VoiceControls onTranscript={vi.fn()} />);

    const pttBtn = screen.getByRole('button', { name: /push to talk/i });
    await act(async () => {
      fireEvent.click(pttBtn);
    });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument();
    });

    const doneBtn = screen.getByRole('button', { name: /finish and transcribe/i });
    await act(async () => {
      fireEvent.click(doneBtn);
    });

    await waitFor(() => {
      expect(
        screen.getByText(/FastAPI sidecar returned 500 internal error/i)
      ).toBeInTheDocument();
    });
  });

  it('integrates seamlessly with ChatInput, populating input textarea on transcript', async () => {
    mockGetUserMedia.mockResolvedValueOnce(new MockMediaStream());
    const onSendMessage = vi.fn();

    vi.spyOn(api, 'transcribeAudio').mockResolvedValueOnce({
      text: 'నమస్కారం ఐరా, మీరు ఎలా ఉన్నారు?',
      language: 'te',
      duration_seconds: 2.5,
      processing_time_ms: 10.0,
      model_name: 'mock-whisper-v1',
      confidence: 0.99,
    });

    render(
      <ChatInput
        onSendMessage={onSendMessage}
        onStop={vi.fn()}
        isStreaming={false}
        disabled={false}
      />
    );

    const textarea = screen.getByPlaceholderText('Ask Aira anything...');
    expect(textarea).toHaveValue('');

    // Select Telugu
    const langSelect = screen.getByLabelText(/voice language/i);
    fireEvent.change(langSelect, { target: { value: 'te' } });

    // Start & finish voice recording
    const pttBtn = screen.getByRole('button', { name: /push to talk/i });
    await act(async () => {
      fireEvent.click(pttBtn);
    });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument();
    });

    const doneBtn = screen.getByRole('button', { name: /finish and transcribe/i });
    await act(async () => {
      fireEvent.click(doneBtn);
    });

    // Verify textarea populated with Telugu transcript
    await waitFor(() => {
      expect(textarea).toHaveValue('నమస్కారం ఐరా, మీరు ఎలా ఉన్నారు?');
    });

    // Send the message
    const sendBtn = screen.getByTitle('Send message');
    fireEvent.click(sendBtn);

    expect(onSendMessage).toHaveBeenCalledWith('నమస్కారం ఐరా, మీరు ఎలా ఉన్నారు?');
    expect(textarea).toHaveValue('');
  });

  it('falls back to unconstrained audio constraints if 16 kHz getUserMedia constraint fails', async () => {
    const overconstrainedErr = Object.assign(new Error('Constraint rejected'), {
      name: 'OverconstrainedError',
    });
    const fallbackStream = new MockMediaStream();
    mockGetUserMedia
      .mockRejectedValueOnce(overconstrainedErr)
      .mockResolvedValueOnce(fallbackStream);

    render(<VoiceControls onTranscript={vi.fn()} />);

    const pttBtn = screen.getByRole('button', { name: /push to talk/i });
    await act(async () => {
      fireEvent.click(pttBtn);
    });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument();
    });

    expect(mockGetUserMedia).toHaveBeenCalledTimes(2);
    expect(mockGetUserMedia).toHaveBeenNthCalledWith(2, {
      audio: { echoCancellation: true, noiseSuppression: true },
    });
  });

  describe('VAD auto-endpointing, empty transcripts, inactive recorder, and cleanup', () => {
    let originalAudioContext: any;
    let originalRaf: any;
    let originalCancelRaf: any;

    function setupVadMock(initialRms = 0.0, initialDcOffset = 0.0) {
      let currentSampleVal = initialRms;
      let currentDcOffset = initialDcOffset;
      const sourceNode = {
        connect: vi.fn(),
        disconnect: vi.fn(),
      };
      const analyserNode = {
        fftSize: 2048,
        disconnect: vi.fn(),
        getFloatTimeDomainData: vi.fn((arr: Float32Array) => {
          // Synthesize alternating AC signal with optional DC bias so AC RMS == currentSampleVal
          for (let i = 0; i < arr.length; i++) {
            arr[i] = currentDcOffset + (i % 2 === 0 ? currentSampleVal : -currentSampleVal);
          }
        }),
      };
      const audioCtx = {
        state: 'running' as 'running' | 'closed' | 'suspended',
        createMediaStreamSource: vi.fn(() => sourceNode),
        createAnalyser: vi.fn(() => analyserNode),
        resume: vi.fn().mockResolvedValue(undefined),
        close: vi.fn().mockImplementation(async () => {
          audioCtx.state = 'closed';
        }),
      };

      (window as any).AudioContext = vi.fn().mockImplementation(() => audioCtx);

      return {
        setRms: (val: number, dc = currentDcOffset) => {
          currentSampleVal = val;
          currentDcOffset = dc;
        },
        sourceNode,
        analyserNode,
        audioCtx,
      };
    }

    beforeEach(() => {
      originalAudioContext = (window as any).AudioContext;
      originalRaf = window.requestAnimationFrame;
      originalCancelRaf = window.cancelAnimationFrame;
    });

    afterEach(() => {
      vi.useRealTimers();
      (window as any).AudioContext = originalAudioContext;
      window.requestAnimationFrame = originalRaf;
      window.cancelAnimationFrame = originalCancelRaf;
    });

    it('detects speech followed by trailing silence and triggers exactly one transcription without auto-sending', async () => {
      vi.useFakeTimers();
      let nowMs = 1000;
      vi.spyOn(Date, 'now').mockImplementation(() => nowMs);

      let rafId = 1;
      const rafCallbacks = new Map<number, FrameRequestCallback>();
      window.requestAnimationFrame = vi.fn((cb: FrameRequestCallback) => {
        const id = rafId++;
        rafCallbacks.set(id, cb);
        return id;
      });
      window.cancelAnimationFrame = vi.fn((id: number) => {
        rafCallbacks.delete(id);
      });

      const flushNextRaf = async () => {
        const pending = Array.from(rafCallbacks.entries());
        rafCallbacks.clear();
        for (const [, cb] of pending) {
          cb(nowMs);
        }
        await Promise.resolve();
      };

      const vad = setupVadMock(0.0);
      const mockStream = new MockMediaStream();
      mockGetUserMedia.mockResolvedValueOnce(mockStream);
      const onSendMessage = vi.fn();

      const transcribeSpy = vi.spyOn(api, 'transcribeAudio').mockResolvedValueOnce({
        text: 'Check my afternoon calendar',
        language: 'en',
        duration_seconds: 2.0,
        processing_time_ms: 15.0,
        model_name: 'faster-whisper-base',
        confidence: 0.99,
      });

      render(
        <ChatInput
          onSendMessage={onSendMessage}
          onStop={vi.fn()}
          isStreaming={false}
          disabled={false}
        />
      );

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /push to talk/i }));
        await Promise.resolve();
      });

      expect(screen.getByText(/listening.../i)).toBeInTheDocument();

      // 1. Initial silence + startup transient + brief noise spike must NOT trigger speech detection
      vad.setRms(0.002, 0.015); // quiet mic open inside first 350ms grace window
      nowMs += 100;
      await act(async () => {
        await flushNextRaf();
      });
      vad.setRms(0.08, 0.02); // loud startup transient inside first 350ms grace window
      nowMs += 150;
      await act(async () => {
        await flushNextRaf();
      });

      vad.setRms(0.002, 0.015); // ambient floor with DC offset after grace settles
      for (let i = 0; i < 4; i++) {
        nowMs += 1000;
        await act(async () => {
          await flushNextRaf();
        });
      }
      // Single brief post-grace spike (< 150ms sustained duration) must also NOT latch
      vad.setRms(0.08, 0.0);
      nowMs += 50;
      await act(async () => {
        await flushNextRaf();
      });
      vad.setRms(0.001, 0.0);
      nowMs += 50;
      await act(async () => {
        await flushNextRaf();
      });
      expect(transcribeSpy).not.toHaveBeenCalled();
      expect(screen.getByText(/listening.../i)).toBeInTheDocument();

      // 2. Genuine sustained spoken audio (>= 150ms across frames) latches speech detection
      vad.setRms(0.08, 0.0);
      nowMs += 50;
      await act(async () => {
        await flushNextRaf();
      });
      nowMs += 160;
      await act(async () => {
        await flushNextRaf();
      });
      expect(transcribeSpy).not.toHaveBeenCalled();

      // 3. Trailing silence (< 1700ms) does NOT stop yet
      vad.setRms(0.001, 0.0);
      nowMs += 1000;
      await act(async () => {
        await flushNextRaf();
      });
      expect(transcribeSpy).not.toHaveBeenCalled();

      // 4. Trailing silence reaches >= 1700ms -> auto-stops & transcribes once
      nowMs += 800;
      await act(async () => {
        await flushNextRaf();
        await vi.advanceTimersByTimeAsync(20);
        await Promise.resolve();
      });

      expect(transcribeSpy).toHaveBeenCalledTimes(1);
      const textarea = screen.getByPlaceholderText('Ask Aira anything...');
      expect(textarea).toHaveValue('Check my afternoon calendar');
      expect(onSendMessage).not.toHaveBeenCalled();
      expect(vad.sourceNode.disconnect).toHaveBeenCalled();
      expect(vad.analyserNode.disconnect).toHaveBeenCalled();
      expect(vad.audioCtx.close).toHaveBeenCalled();
      expect(mockStream.tracks[0].stop).toHaveBeenCalled();
    });

    it('prevents duplicate transcription if auto-stop and manual Done fire concurrently', async () => {
      vi.useFakeTimers();
      let nowMs = 1000;
      vi.spyOn(Date, 'now').mockImplementation(() => nowMs);

      const vad = setupVadMock(0.0);
      const mockStream = new MockMediaStream();
      mockGetUserMedia.mockResolvedValueOnce(mockStream);

      // Slow FileReader to hold stop in-flight while Done is clicked again
      class SlowFileReader {
        result = '';
        onloadend: (() => void) | null = null;
        onerror: (() => void) | null = null;
        readAsDataURL(_blob: Blob) {
          setTimeout(() => {
            this.result = 'data:audio/webm;base64,YXVkaW8tZGF0YS1zYW1wbGU=';
            this.onloadend?.();
          }, 50);
        }
      }
      (window as any).FileReader = SlowFileReader;

      const transcribeSpy = vi.spyOn(api, 'transcribeAudio').mockResolvedValue({
        text: 'Single request only',
        language: 'en',
        duration_seconds: 1.5,
        processing_time_ms: 10,
        model_name: 'faster-whisper-base',
        confidence: 0.99,
      });

      render(<VoiceControls onTranscript={vi.fn()} />);

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /push to talk/i }));
        await Promise.resolve();
      });

      const doneBtn = screen.getByRole('button', { name: /finish and transcribe/i });
      await act(async () => {
        fireEvent.click(doneBtn);
        fireEvent.click(doneBtn);
        await vi.advanceTimersByTimeAsync(100);
        await Promise.resolve();
      });

      expect(transcribeSpy).toHaveBeenCalledTimes(1);
      expect(vad.audioCtx.close).toHaveBeenCalled();
      expect(mockStream.tracks[0].stop).toHaveBeenCalled();
    });

    it('displays explicit error message on empty STT transcript instead of succeeding silently', async () => {
      const vad = setupVadMock(0.0);
      const mockStream = new MockMediaStream();
      mockGetUserMedia.mockResolvedValueOnce(mockStream);
      const onTranscript = vi.fn();

      vi.spyOn(api, 'transcribeAudio').mockResolvedValueOnce({
        text: '   ',
        language: 'en',
        duration_seconds: 1.4,
        processing_time_ms: 25,
        model_name: 'faster-whisper-base',
        confidence: 0.5,
      });

      render(<VoiceControls onTranscript={onTranscript} />);

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /push to talk/i }));
      });

      await waitFor(() => {
        expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument();
      });

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /finish and transcribe/i }));
      });

      await waitFor(() => {
        expect(
          screen.getByText('No speech was detected. Please speak clearly and try again.')
        ).toBeInTheDocument();
      });
      expect(onTranscript).not.toHaveBeenCalled();
      expect(screen.queryByText(/listening.../i)).not.toBeInTheDocument();
      expect(vad.audioCtx.close).toHaveBeenCalled();
      expect(mockStream.tracks[0].stop).toHaveBeenCalled();
    });

    it('handles inactive MediaRecorder deterministically without leaving Listening state stuck', async () => {
      const vad = setupVadMock(0.0);
      const mockStream = new MockMediaStream();
      mockGetUserMedia.mockResolvedValueOnce(mockStream);
      const transcribeSpy = vi.spyOn(api, 'transcribeAudio');

      render(<VoiceControls onTranscript={vi.fn()} />);

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /push to talk/i }));
      });

      await waitFor(() => {
        expect(screen.getByText(/listening.../i)).toBeInTheDocument();
      });

      // Simulate recorder unexpectedly becoming inactive before Done is clicked
      (globalThis as any).lastMediaRecorderInstance.state = 'inactive';

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /finish and transcribe/i }));
      });

      await waitFor(() => {
        expect(screen.queryByText(/listening.../i)).not.toBeInTheDocument();
        expect(
          screen.getByText(/No audio data captured. Please try speaking into the microphone./i)
        ).toBeInTheDocument();
      });

      expect(transcribeSpy).not.toHaveBeenCalled();
      expect(vad.audioCtx.close).toHaveBeenCalled();
      expect(mockStream.tracks[0].stop).toHaveBeenCalled();
    });

    it('cleans up AudioContext, analyser, animation frames, and tracks on Cancel and unmount', async () => {
      const cancelRafSpy = vi.spyOn(window, 'cancelAnimationFrame');
      const vad = setupVadMock(0.0);
      const mockStream = new MockMediaStream();
      mockGetUserMedia.mockResolvedValueOnce(mockStream);
      const transcribeSpy = vi.spyOn(api, 'transcribeAudio');

      const { unmount } = render(<VoiceControls onTranscript={vi.fn()} />);

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /push to talk/i }));
      });

      await waitFor(() => {
        expect(screen.getByRole('button', { name: /cancel recording/i })).toBeInTheDocument();
      });

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /cancel recording/i }));
      });

      expect(transcribeSpy).not.toHaveBeenCalled();
      expect(cancelRafSpy).toHaveBeenCalled();
      expect(vad.sourceNode.disconnect).toHaveBeenCalled();
      expect(vad.analyserNode.disconnect).toHaveBeenCalled();
      expect(vad.audioCtx.close).toHaveBeenCalled();
      expect(mockStream.tracks[0].stop).toHaveBeenCalled();

      // Also verify clean unmount when recording
      const mockStream2 = new MockMediaStream();
      mockGetUserMedia.mockResolvedValueOnce(mockStream2);
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /push to talk/i }));
      });
      await waitFor(() => {
        expect(screen.getByText(/listening.../i)).toBeInTheDocument();
      });
      unmount();
      expect(mockStream2.tracks[0].stop).toHaveBeenCalled();
    });

    it('surfaces explicit ApiError diagnostics and keeps manual PTT non-auto-submitting while hands-free auto-submits', async () => {
      const vad = setupVadMock(0.0);
      const mockStream = new MockMediaStream();
      mockGetUserMedia.mockResolvedValue(mockStream);

      const onTranscript = vi.fn();
      const onAutoSubmit = vi.fn();

      // 1. Tauri/IPC string or ApiError 429 must never mask exact reason behind generic message
      const { ApiError } = await import('../api/client');
      vi.spyOn(api, 'transcribeAudio')
        .mockRejectedValueOnce(new ApiError(429, "Inference engine is busy with 'llm'."))
        .mockResolvedValueOnce({
          text: 'Manual transcript text',
          language: 'en',
          duration_seconds: 1.0,
          processing_time_ms: 20,
          model_name: 'faster-whisper-base',
        })
        .mockResolvedValueOnce({
          text: 'Hands-free command',
          language: 'en',
          duration_seconds: 1.0,
          processing_time_ms: 20,
          model_name: 'faster-whisper-base',
        });

      render(
        <VoiceControls
          onTranscript={onTranscript}
          onAutoSubmitTranscript={onAutoSubmit}
        />
      );

      // Case A: Manual PTT hits 429 -> clear busy message displayed
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /push to talk/i }));
      });
      await waitFor(() => expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument());
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /finish and transcribe/i }));
      });
      await waitFor(() => {
        expect(
          screen.getByText('Speech engine is busy with another task. Please wait a moment and try again.')
        ).toBeInTheDocument();
      });

      // Case B: Manual PTT success -> goes ONLY to onTranscript (textarea review), NEVER auto-submits
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /push to talk/i }));
      });
      await waitFor(() => expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument());
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /finish and transcribe/i }));
      });
      await waitFor(() => expect(onTranscript).toHaveBeenCalledWith('Manual transcript text'));
      expect(onAutoSubmit).not.toHaveBeenCalled();

      // Case C: Hands-free trigger -> goes ONLY to onAutoSubmitTranscript
      await act(async () => {
        window.dispatchEvent(
          new CustomEvent('aira-trigger-voice-recording', { detail: { source: 'hands_free' } })
        );
      });
      await waitFor(() => expect(screen.getByRole('button', { name: /finish and transcribe/i })).toBeInTheDocument());
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: /finish and transcribe/i }));
      });
      await waitFor(() => expect(onAutoSubmit).toHaveBeenCalledWith('Hands-free command'));
      expect(vad.audioCtx.close).toHaveBeenCalled();
    });

    it('closes 5-second follow-up window quietly on initial no-speech timeout without calling STT', async () => {
      vi.useFakeTimers();
      try {
        setupVadMock(0.0);
        const mockStream = new MockMediaStream();
        mockGetUserMedia.mockResolvedValueOnce(mockStream);
        const transcribeSpy = vi.spyOn(api, 'transcribeAudio');
        const onNoSpeech = vi.fn();

        render(
          <VoiceControls
            onTranscript={vi.fn()}
            onAutoSubmitTranscript={vi.fn()}
            onHandsFreeNoSpeech={onNoSpeech}
          />
        );

        await act(async () => {
          window.dispatchEvent(
            new CustomEvent('aira-trigger-voice-recording', {
              detail: { source: 'hands_free', initialSilenceTimeoutMs: 5000 },
            })
          );
          await Promise.resolve();
        });

        expect(screen.getByText(/listening.../i)).toBeInTheDocument();

        await act(async () => {
          vi.advanceTimersByTime(5050);
          await Promise.resolve();
        });

        expect(onNoSpeech).toHaveBeenCalledTimes(1);
        expect(transcribeSpy).not.toHaveBeenCalled();
        expect(screen.queryByText(/listening.../i)).not.toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(mockStream.tracks[0].stop).toHaveBeenCalled();
      } finally {
        vi.useRealTimers();
      }
    });

    it('prevents startup grace spikes and adaptive ambient floor from cancelling initial silence timeout', async () => {
      vi.useFakeTimers();
      let nowMs = 1000;
      vi.spyOn(Date, 'now').mockImplementation(() => nowMs);

      let rafId = 1;
      const rafCallbacks = new Map<number, FrameRequestCallback>();
      window.requestAnimationFrame = vi.fn((cb: FrameRequestCallback) => {
        const id = rafId++;
        rafCallbacks.set(id, cb);
        return id;
      });
      window.cancelAnimationFrame = vi.fn((id: number) => {
        rafCallbacks.delete(id);
      });
      const flushNextRaf = async () => {
        const pending = Array.from(rafCallbacks.entries());
        rafCallbacks.clear();
        for (const [, cb] of pending) {
          cb(nowMs);
        }
        await Promise.resolve();
      };

      try {
        // Elevated baseline ambient AC RMS (0.018) + DC bias during startup grace -> adaptive threshold 0.045
        const vad = setupVadMock(0.018, 0.025);
        const mockStream = new MockMediaStream();
        mockGetUserMedia.mockResolvedValueOnce(mockStream);
        const transcribeSpy = vi.spyOn(api, 'transcribeAudio');
        const onNoSpeech = vi.fn();

        render(
          <VoiceControls
            onTranscript={vi.fn()}
            onAutoSubmitTranscript={vi.fn()}
            onHandsFreeNoSpeech={onNoSpeech}
          />
        );

        await act(async () => {
          window.dispatchEvent(
            new CustomEvent('aira-trigger-voice-recording', {
              detail: { source: 'hands_free', initialSilenceTimeoutMs: 5000 },
            })
          );
          await Promise.resolve();
        });

        // Frames inside 350ms grace window measure ambient baseline without latching speech
        nowMs += 150;
        await act(async () => {
          await flushNextRaf();
        });
        nowMs += 150;
        await act(async () => {
          await flushNextRaf();
        });

        // Settle baseline after 350ms, then inject ambient fluctuation 0.030 (< adaptive 0.045)
        nowMs += 100;
        vad.setRms(0.03, 0.025);
        await act(async () => {
          await flushNextRaf();
        });
        nowMs += 200;
        await act(async () => {
          await flushNextRaf();
        });

        // Initial silence timer must STILL fire at 5000ms (was NOT prematurely cancelled!)
        await act(async () => {
          vi.advanceTimersByTime(5050);
          await Promise.resolve();
        });

        expect(onNoSpeech).toHaveBeenCalledTimes(1);
        expect(transcribeSpy).not.toHaveBeenCalled();
        expect(mockStream.tracks[0].stop).toHaveBeenCalled();
      } finally {
        vi.useRealTimers();
      }
    });
  });
});
