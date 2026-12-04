import React, { useState } from 'react';
import { Volume2, Square, Loader2, Bot, User, ChevronDown } from 'lucide-react';
import { Message, SupportedLanguage } from '../types';

export interface MessageBubbleProps {
  message: Message;
  isPlayingTTS?: boolean;
  isLoadingTTS?: boolean;
  onPlayTTS?: (messageId: string, text: string, language?: SupportedLanguage) => void;
  onStopTTS?: () => void;
}

export const MessageBubble: React.FC<MessageBubbleProps> = ({
  message,
  isPlayingTTS = false,
  isLoadingTTS = false,
  onPlayTTS,
  onStopTTS,
}) => {
  const [selectedLanguage, setSelectedLanguage] = useState<SupportedLanguage>('en');
  const isUser = message.role === 'user';
  const time = new Date(message.created_at).toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  });

  const canSpeak = !isUser && message.status === 'completed' && Boolean(message.content?.trim());

  const handleToggleSpeak = () => {
    if (isPlayingTTS) {
      onStopTTS?.();
    } else if (canSpeak && onPlayTTS) {
      onPlayTTS(message.id, message.content, selectedLanguage);
    }
  };

  return (
    <div className={`message-bubble-wrapper ${isUser ? 'user' : 'assistant'}`}>
      {/* Avatar */}
      <div className={`message-avatar ${isUser ? 'user' : 'assistant'}`}>
        {isUser ? <User size={15} /> : <Bot size={16} />}
      </div>

      {/* Bubble Card Container */}
      <div className={`message-bubble-card ${isUser ? 'user' : 'assistant'}`}>
        <div className="message-content-text">{message.content}</div>

        {/* Message Meta Footer */}
        <div className="message-meta-footer">
          <span className="message-timestamp">{time}</span>

          {message.status === 'streaming' && (
            <span className="message-status-tag streaming">
              <span className="typing-dot" />
              <span>(typing...)</span>
            </span>
          )}
          {message.status === 'cancelled' && (
            <span className="message-status-tag cancelled">(cancelled)</span>
          )}
          {message.status === 'failed' && (
            <span className="message-status-tag error">(error)</span>
          )}

          {/* TTS Audio Controls for Assistant Messages */}
          {canSpeak && onPlayTTS && (
            <div className="tts-bubble-controls">
              {/* Custom Styled Language Selector Dropdown */}
              <div className="custom-tts-lang-dropdown">
                <select
                  aria-label="Speech Language"
                  className="tts-lang-select"
                  value={selectedLanguage}
                  onChange={(e) => setSelectedLanguage(e.target.value as SupportedLanguage)}
                  disabled={isPlayingTTS || isLoadingTTS}
                  title="Select speech language"
                >
                  <option value="en">EN</option>
                  <option value="hi">HI</option>
                  <option value="te">TE</option>
                </select>
                <ChevronDown size={11} className="dropdown-caret-icon" />
              </div>

              {/* Custom Styled Speak / Stop Button */}
              <button
                type="button"
                className={`tts-action-btn ${isPlayingTTS ? 'playing' : ''} ${isLoadingTTS ? 'loading' : ''}`}
                onClick={handleToggleSpeak}
                disabled={isLoadingTTS}
                aria-label={isPlayingTTS ? 'Stop speech' : isLoadingTTS ? 'Synthesizing speech' : 'Speak message'}
                title={isPlayingTTS ? 'Stop speech' : 'Read aloud with local TTS'}
              >
                {isLoadingTTS ? (
                  <>
                    <Loader2 size={12} className="spin-icon" />
                    <span>Synthesizing...</span>
                  </>
                ) : isPlayingTTS ? (
                  <>
                    <Square size={11} fill="currentColor" />
                    <span>Stop</span>
                  </>
                ) : (
                  <>
                    <Volume2 size={12} />
                    <span>Speak</span>
                  </>
                )}
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
