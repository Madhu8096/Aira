import React, { useState, useRef, useEffect } from 'react';
import {
  Send,
  Square,
  Search,
  Image,
  Lightbulb,
  Compass,
} from 'lucide-react';
import { VoiceControls } from './VoiceControls';

interface ChatInputProps {
  onSendMessage: (text: string) => void;
  onAutoSubmitTranscript?: (text: string) => void;
  onHandsFreeNoSpeech?: () => void;
  onHandsFreeCancel?: () => void;
  onHandsFreeError?: (error: string) => void;
  onStop: () => void;
  isStreaming: boolean;
  disabled: boolean;
  initialValue?: string;
  onSelectAction?: (actionPrompt: string) => void;
}

export const ChatInput: React.FC<ChatInputProps> = ({
  onSendMessage,
  onAutoSubmitTranscript,
  onHandsFreeNoSpeech,
  onHandsFreeCancel,
  onHandsFreeError,
  onStop,
  isStreaming,
  disabled,
  initialValue,
  onSelectAction,
}) => {
  const [input, setInput] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (initialValue !== undefined && initialValue !== '') {
      setInput(initialValue);
      if (textareaRef.current) {
        textareaRef.current.focus();
      }
    }
  }, [initialValue]);

  useEffect(() => {
    if (!disabled && textareaRef.current) {
      textareaRef.current.focus();
    }
  }, [disabled]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  const handleSubmit = () => {
    if (!input.trim() || disabled || isStreaming) return;
    onSendMessage(input.trim());
    setInput('');
  };

  const handleVoiceTranscript = (text: string) => {
    setInput((prev) => (prev.trim() ? `${prev.trim()} ${text}` : text));
    if (textareaRef.current) {
      textareaRef.current.focus();
    }
  };

  // Quick Action Buttons directly under the input bar as in IMAGE 1
  const quickActions = [
    { id: 'search', label: 'Smart Search', icon: <Search size={14} />, prompt: 'Search and summarize: ' },
    { id: 'image', label: 'Generate Image', icon: <Image size={14} />, prompt: 'Generate an image concept of: ' },
    { id: 'brainstorm', label: 'Brainstorm', icon: <Lightbulb size={14} />, prompt: 'Brainstorm creative ideas for: ' },
    { id: 'more', label: 'More', icon: <Compass size={14} />, prompt: 'Provide a breakdown of ' },
  ];

  const handleActionClick = (prompt: string) => {
    if (onSelectAction) {
      onSelectAction(prompt);
    } else {
      setInput(prompt);
      if (textareaRef.current) {
        textareaRef.current.focus();
      }
    }
  };

  return (
    <div className="chat-composer-wrapper">
      <VoiceControls
        onTranscript={handleVoiceTranscript}
        onAutoSubmitTranscript={onAutoSubmitTranscript}
        onHandsFreeNoSpeech={onHandsFreeNoSpeech}
        onHandsFreeCancel={onHandsFreeCancel}
        onHandsFreeError={onHandsFreeError}
        disabled={disabled || isStreaming}
        inputArea={(voiceButtons) => (
          <div className="composer-input-pill">
            {/* Microphone button inside or aligned */}
            <div className="composer-voice-actions">
              {voiceButtons}
            </div>

            {/* Main Text Input */}
            <textarea
              ref={textareaRef}
              className="composer-textarea"
              placeholder="Ask Aira anything..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={disabled && !isStreaming}
              rows={1}
            />

            {/* Send or Stop Button */}
            <div className="composer-send-wrap">
              {isStreaming ? (
                <button
                  type="button"
                  className="composer-stop-btn"
                  onClick={onStop}
                  title="Stop generation"
                  aria-label="Stop generation"
                >
                  <Square size={16} fill="currentColor" />
                </button>
              ) : (
                <button
                  type="button"
                  className="composer-send-btn"
                  onClick={handleSubmit}
                  disabled={!input.trim() || disabled}
                  title="Send message"
                  aria-label="Send message"
                >
                  <Send size={16} />
                </button>
              )}
            </div>
          </div>
        )}
      />

      {/* Row of Action Badges Below Input as in IMAGE 1 */}
      <div className="composer-quick-actions-row">
        {quickActions.map((action) => (
          <button
            key={action.id}
            type="button"
            className="composer-action-pill-btn"
            onClick={() => handleActionClick(action.prompt)}
          >
            <span className="action-pill-icon">{action.icon}</span>
            <span className="action-pill-text">{action.label}</span>
          </button>
        ))}
      </div>
    </div>
  );
};
