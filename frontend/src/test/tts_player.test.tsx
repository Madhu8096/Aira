import { render, screen, fireEvent, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { MessageBubble } from '../components/MessageBubble';
import { useAudioPlayer } from '../hooks/useAudioPlayer';
import { api, ApiError } from '../api/client';
import { Message } from '../types';
import { renderHook } from '@testing-library/react';

// Mock Web Audio API
class MockAudioBufferSourceNode {
  buffer: any = null;
  onended: (() => void) | null = null;
  connect = vi.fn();
  disconnect = vi.fn();
  start = vi.fn();
  stop = vi.fn().mockImplementation(() => {
    this.onended?.();
  });
}

class MockGainNode {
  connect = vi.fn();
  disconnect = vi.fn();
}

class MockAudioContext {
  state: 'suspended' | 'running' | 'closed' = 'running';
  destination = {};
  resume = vi.fn().mockResolvedValue(undefined);
  close = vi.fn().mockResolvedValue(undefined);
  createBufferSource = vi.fn().mockReturnValue(new MockAudioBufferSourceNode());
  createGain = vi.fn().mockReturnValue(new MockGainNode());
  decodeAudioData = vi.fn().mockImplementation((_buffer: ArrayBuffer) => {
    return Promise.resolve({
      duration: 1.5,
      sampleRate: 22050,
      numberOfChannels: 1,
    });
  });
}

describe('Frontend TTS Audio Player and UI Controls', () => {
  let originalAudioContext: any;
  let originalAtob: any;

  beforeEach(() => {
    vi.restoreAllMocks();
    originalAudioContext = (window as any).AudioContext;
    originalAtob = window.atob;

    (window as any).AudioContext = MockAudioContext;
    window.atob = vi.fn().mockReturnValue('RIFF....WAVEfmt ');
  });

  afterEach(() => {
    (window as any).AudioContext = originalAudioContext;
    window.atob = originalAtob;
  });

  const assistantMsg: Message = {
    id: 'msg-asst-1',
    conversation_id: 'conv-1',
    role: 'assistant',
    content: 'Hello, I am Aira AI, your local assistant.',
    status: 'completed',
    created_at: '2026-11-30T10:00:00Z',
    updated_at: '2026-11-30T10:00:00Z',
  };

  const userMsg: Message = {
    id: 'msg-user-1',
    conversation_id: 'conv-1',
    role: 'user',
    content: 'Hi Aira',
    status: 'completed',
    created_at: '2026-11-30T10:00:00Z',
    updated_at: '2026-11-30T10:00:00Z',
  };

  it('renders Speak button for completed assistant messages and does not render for user messages', () => {
    const onPlayTTS = vi.fn();
    const onStopTTS = vi.fn();

    const { rerender } = render(
      <MessageBubble
        message={assistantMsg}
        onPlayTTS={onPlayTTS}
        onStopTTS={onStopTTS}
      />
    );

    expect(screen.getByRole('button', { name: /speak message/i })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: /speech language/i })).toBeInTheDocument();

    // Rerender as user message
    rerender(
      <MessageBubble
        message={userMsg}
        onPlayTTS={onPlayTTS}
        onStopTTS={onStopTTS}
      />
    );

    expect(screen.queryByRole('button', { name: /speak message/i })).not.toBeInTheDocument();
  });

  it('triggers onPlayTTS with selected language on Speak button click', () => {
    const onPlayTTS = vi.fn();
    const onStopTTS = vi.fn();

    render(
      <MessageBubble
        message={assistantMsg}
        onPlayTTS={onPlayTTS}
        onStopTTS={onStopTTS}
      />
    );

    // Change language to Hindi
    const select = screen.getByRole('combobox', { name: /speech language/i });
    fireEvent.change(select, { target: { value: 'hi' } });

    // Click Speak
    const speakBtn = screen.getByRole('button', { name: /speak message/i });
    fireEvent.click(speakBtn);

    expect(onPlayTTS).toHaveBeenCalledWith(
      'msg-asst-1',
      'Hello, I am Aira AI, your local assistant.',
      'hi'
    );
  });

  it('displays Stop button and triggers onStopTTS when isPlayingTTS is true', () => {
    const onPlayTTS = vi.fn();
    const onStopTTS = vi.fn();

    render(
      <MessageBubble
        message={assistantMsg}
        isPlayingTTS={true}
        onPlayTTS={onPlayTTS}
        onStopTTS={onStopTTS}
      />
    );

    const stopBtn = screen.getByRole('button', { name: /stop speech/i });
    expect(stopBtn).toBeInTheDocument();
    expect(screen.getByText('Stop')).toBeInTheDocument();

    fireEvent.click(stopBtn);
    expect(onStopTTS).toHaveBeenCalled();
  });

  it('displays Synthesizing state when isLoadingTTS is true', () => {
    render(
      <MessageBubble
        message={assistantMsg}
        isLoadingTTS={true}
        onPlayTTS={vi.fn()}
        onStopTTS={vi.fn()}
      />
    );

    const btn = screen.getByRole('button', { name: /synthesizing speech/i });
    expect(btn).toBeInTheDocument();
    expect(btn).toBeDisabled();
    expect(screen.getByText(/synthesizing.../i)).toBeInTheDocument();
  });

  it('useAudioPlayer hook successfully synthesizes, decodes, and plays audio', async () => {
    const mockTtsResponse = {
      audio_base64: 'UklGRgAAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=',
      mime_type: 'audio/wav',
      duration_seconds: 1.5,
      processing_time_ms: 45.2,
      sample_rate: 22050,
      language: 'en',
      voice_name: 'piper-en_US-libritts_r-medium',
    };

    const synthSpy = vi.spyOn(api, 'synthesizeSpeech').mockResolvedValue(mockTtsResponse);

    const { result } = renderHook(() => useAudioPlayer());

    expect(result.current.isPlaying).toBe(false);
    expect(result.current.isLoading).toBe(false);

    // Call play
    await act(async () => {
      await result.current.play('msg-1', 'Hello world', 'en');
    });

    expect(synthSpy).toHaveBeenCalledWith({
      text: 'Hello world',
      language: 'en',
    });

    expect(result.current.isPlaying).toBe(true);
    expect(result.current.activeMessageId).toBe('msg-1');
    expect(result.current.error).toBeNull();

    // Call stop
    act(() => {
      result.current.stop();
    });

    expect(result.current.isPlaying).toBe(false);
    expect(result.current.activeMessageId).toBeNull();
  });

  it('useAudioPlayer handles 429 lock busy error gracefully', async () => {
    vi.spyOn(api, 'synthesizeSpeech').mockRejectedValue(
      new ApiError(429, 'Inference engine is busy with "llm"')
    );

    const { result } = renderHook(() => useAudioPlayer());

    await act(async () => {
      await result.current.play('msg-1', 'Hello world', 'en');
    });

    expect(result.current.isPlaying).toBe(false);
    expect(result.current.isLoading).toBe(false);
    expect(result.current.error).toMatch(/Voice engine is busy with another task/i);
  });
});
