import React, { useState } from 'react';
import { Mic, Square, X, Loader2, Volume2, AlertCircle, ChevronDown } from 'lucide-react';
import { SupportedLanguage, STTResponse } from '../types';
import { useVoiceRecorder } from '../hooks/useVoiceRecorder';

export interface VoiceTriggerDetail {
  source?: 'hands_free' | 'manual_ptt';
  initialSilenceTimeoutMs?: number;
}

export interface VoiceControlsProps {
  onTranscript: (text: string) => void;
  onAutoSubmitTranscript?: (text: string) => void;
  onHandsFreeNoSpeech?: () => void;
  onHandsFreeCancel?: () => void;
  onHandsFreeError?: (error: string) => void;
  disabled?: boolean;
  inputArea?: (voiceButtons: React.ReactNode) => React.ReactNode;
}

export const VoiceControls: React.FC<VoiceControlsProps> = ({
  onTranscript,
  onAutoSubmitTranscript,
  onHandsFreeNoSpeech,
  onHandsFreeCancel,
  onHandsFreeError,
  disabled = false,
  inputArea,
}) => {
  const [selectedLanguage, setSelectedLanguage] = useState<SupportedLanguage>('auto');
  const [transcriptInfo, setTranscriptInfo] = useState<STTResponse | null>(null);
  const captureSourceRef = React.useRef<'manual_ptt' | 'hands_free'>('manual_ptt');

  const {
    errorMessage,
    duration,
    startRecording,
    stopRecording,
    cancelRecording,
    clearError,
    isRecording,
    isTranscribing,
    isRequesting,
  } = useVoiceRecorder({
    language: selectedLanguage,
    onTranscriptionSuccess: (result) => {
      const source = captureSourceRef.current;
      captureSourceRef.current = 'manual_ptt';
      if (source === 'hands_free' && onAutoSubmitTranscript) {
        onAutoSubmitTranscript(result.text);
      } else {
        onTranscript(result.text);
      }
      setTranscriptInfo(result);
      setTimeout(() => setTranscriptInfo(null), 4000);
    },
    onTranscriptionError: (err) => {
      const source = captureSourceRef.current;
      captureSourceRef.current = 'manual_ptt';
      setTranscriptInfo(null);
      if (source === 'hands_free') {
        onHandsFreeError?.(err);
      }
    },
  });

  React.useEffect(() => {
    if (isRecording) {
      setTranscriptInfo(null);
    }
  }, [isRecording]);

  const beginPttRecording = React.useCallback(async () => {
    captureSourceRef.current = 'manual_ptt';
    window.dispatchEvent(new CustomEvent('aira-ptt-recording-start'));
    const started = await startRecording();
    if (!started) {
      window.dispatchEvent(new CustomEvent('aira-ptt-recording-stop'));
    }
  }, [startRecording]);

  const handleCancelRecording = React.useCallback(() => {
    const wasHandsFree = captureSourceRef.current === 'hands_free';
    captureSourceRef.current = 'manual_ptt';
    cancelRecording();
    if (wasHandsFree) {
      onHandsFreeCancel?.();
    }
  }, [cancelRecording, onHandsFreeCancel]);

  React.useEffect(() => {
    const handleVoiceTrigger = (event: Event) => {
      const customDetail = (event as CustomEvent<VoiceTriggerDetail | undefined>)?.detail;
      const source = customDetail?.source ?? 'hands_free';
      if (!isRecording && !isTranscribing && !disabled) {
        captureSourceRef.current = source;
        window.dispatchEvent(new CustomEvent('aira-ptt-recording-start'));
        void startRecording({
          initialSilenceTimeoutMs: customDetail?.initialSilenceTimeoutMs,
          onNoSpeechTimeout: () => {
            captureSourceRef.current = 'manual_ptt';
            onHandsFreeNoSpeech?.();
          },
        }).then((started) => {
          if (!started) {
            captureSourceRef.current = 'manual_ptt';
            window.dispatchEvent(new CustomEvent('aira-ptt-recording-stop'));
            if (source === 'hands_free') {
              onHandsFreeCancel?.();
            }
          }
        });
      } else if (source === 'hands_free') {
        onHandsFreeCancel?.();
      }
    };
    window.addEventListener('aira-trigger-voice-recording', handleVoiceTrigger);
    return () => {
      window.removeEventListener('aira-trigger-voice-recording', handleVoiceTrigger);
    };
  }, [isRecording, isTranscribing, disabled, startRecording, onHandsFreeNoSpeech, onHandsFreeCancel]);

  // Temporarily mute background wake-word detection while manual/triggered PTT recording is active
  React.useEffect(() => {
    if (isRecording || isRequesting) {
      window.dispatchEvent(new CustomEvent('aira-ptt-recording-start'));
      return () => {
        window.dispatchEvent(new CustomEvent('aira-ptt-recording-stop'));
      };
    }
  }, [isRecording, isRequesting]);

  // Keep wake-word paused seamlessly while STT transcription is in flight
  React.useEffect(() => {
    if (isTranscribing) {
      window.dispatchEvent(new CustomEvent('aira-ptt-transcribing-start'));
      return () => {
        window.dispatchEvent(new CustomEvent('aira-ptt-transcribing-stop'));
      };
    }
  }, [isTranscribing]);

  const formatTime = (secs: number) => {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  };

  const statusBanners = (
    <div className="voice-status-area">
      {/* Active Recording Bar */}
      {isRecording && (
        <div className="recording-bar" role="status" aria-label="Recording audio">
          <div className="recording-status">
            <span className="recording-pulse" />
            <span className="recording-label">Listening...</span>
            <span className="recording-timer">{formatTime(duration)}</span>
          </div>

          <div className="recording-actions">
            <button
              type="button"
              className="voice-action-btn cancel"
              onClick={handleCancelRecording}
              title="Cancel and discard recording"
              aria-label="Cancel recording"
            >
              <X size={13} />
              <span>Cancel</span>
            </button>
            <button
              type="button"
              className="voice-action-btn done"
              onClick={stopRecording}
              title="Finish and transcribe"
              aria-label="Finish and transcribe"
            >
              <Square size={11} fill="white" />
              <span>Done</span>
            </button>
          </div>
        </div>
      )}

      {/* Transcribing Indicator */}
      {isTranscribing && (
        <div className="transcribing-bar" role="status" aria-label="Transcribing audio">
          <Loader2 size={15} className="spin-icon" />
          <span>Transcribing voice with local STT...</span>
        </div>
      )}

      {/* Transcription Success Badge */}
      {transcriptInfo && !isRecording && !isTranscribing && (
        <div className="transcript-badge" role="status">
          <Volume2 size={13} />
          <span>
            Transcribed ({transcriptInfo.model_name}, {transcriptInfo.duration_seconds}s)
          </span>
          <button
            type="button"
            className="badge-close-btn"
            onClick={() => setTranscriptInfo(null)}
            aria-label="Dismiss transcript badge"
          >
            <X size={12} />
          </button>
        </div>
      )}

      {/* Voice Error Banner */}
      {errorMessage && (
        <div className="voice-error-banner" role="alert">
          <AlertCircle size={14} />
          <span className="voice-error-text">{errorMessage}</span>
          <button
            type="button"
            className="voice-error-close"
            onClick={clearError}
            aria-label="Dismiss error"
          >
            <X size={12} />
          </button>
        </div>
      )}
    </div>
  );

  // Push-to-Talk Button & Custom Styled Language Selector
  const voiceButtons = (
    <div className="voice-ptt-container">
      {/* Microphone Push-to-Talk */}
      <button
        type="button"
        className={`voice-mic-btn ${isRequesting ? 'requesting' : ''} ${isRecording ? 'active' : ''}`}
        onClick={isRecording ? stopRecording : beginPttRecording}
        disabled={disabled || isRequesting || isTranscribing}
        title={
          isRecording
            ? 'Stop recording'
            : isRequesting
            ? 'Requesting microphone permission...'
            : 'Push to talk'
        }
        aria-label={isRecording ? 'Stop recording' : 'Push to talk'}
      >
        {isRequesting ? (
          <Loader2 size={15} className="spin-icon" />
        ) : (
          <Mic size={15} />
        )}
      </button>

      {/* Custom Styled Language Selector */}
      <div className="voice-lang-select-wrapper">
        <select
          className="voice-lang-select"
          value={selectedLanguage}
          onChange={(e) => setSelectedLanguage(e.target.value as SupportedLanguage)}
          disabled={disabled || isRequesting || isRecording || isTranscribing}
          title="Target voice language"
          aria-label="Voice Language"
        >
          <option value="auto">Auto</option>
          <option value="en">EN</option>
          <option value="hi">HI</option>
          <option value="te">TE</option>
        </select>
        <ChevronDown size={10} className="voice-lang-caret" />
      </div>
    </div>
  );

  if (inputArea) {
    return (
      <div className="voice-wrapper">
        {statusBanners}
        {inputArea(voiceButtons)}
      </div>
    );
  }

  return (
    <div className="voice-wrapper">
      {statusBanners}
      {voiceButtons}
    </div>
  );
};
