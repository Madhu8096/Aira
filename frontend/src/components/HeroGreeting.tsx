import React from 'react';
import { AiraRobot } from './AiraRobot';
import {
  FileText,
  CloudSun,
  FileSearch,
  Mail,
} from 'lucide-react';

interface HeroGreetingProps {
  onSelectPrompt: (prompt: string) => void;
}

export const HeroGreeting: React.FC<HeroGreetingProps> = ({ onSelectPrompt }) => {
  // Four exact prompt suggestion bubbles positioned around Aira as in IMAGE 1
  const suggestionBubbles = [
    {
      id: 'content-plan',
      text: 'Create a content plan for this month',
      icon: <FileText size={15} className="bubble-icon text-cyan" />,
      positionClass: 'bubble-top-left',
    },
    {
      id: 'weather',
      text: "What's the weather like tomorrow?",
      icon: <CloudSun size={15} className="bubble-icon text-blue" />,
      positionClass: 'bubble-top-right',
    },
    {
      id: 'summarize-pdf',
      text: 'Summarize this PDF document',
      icon: <FileSearch size={15} className="bubble-icon text-purple" />,
      positionClass: 'bubble-bottom-left',
    },
    {
      id: 'write-email',
      text: 'Help me write an email to my team',
      icon: <Mail size={15} className="bubble-icon text-emerald" />,
      positionClass: 'bubble-bottom-right',
    },
  ];

  return (
    <div className="hero-greeting-container">
      {/* Title greeting */}
      <div className="hero-title-section">
        <h1 className="hero-heading">
          Hello, I'm Aira! <span className="hero-wave">👋</span>
        </h1>
        <p className="hero-subheading">How can I help you today?</p>
      </div>

      {/* Center Robot Stage with Surrounding Floating Suggestion Bubbles */}
      <div className="hero-robot-stage">
        {/* Floating Suggestion Bubbles */}
        <div className="suggestion-bubbles-cluster">
          {suggestionBubbles.map((b) => (
            <button
              key={b.id}
              type="button"
              className={`suggestion-bubble-btn ${b.positionClass}`}
              onClick={() => onSelectPrompt(b.text)}
              title={`Ask: "${b.text}"`}
            >
              <span className="bubble-icon-wrap">{b.icon}</span>
              <span className="bubble-text">{b.text}</span>
            </button>
          ))}
        </div>

        {/* 3D Aira Robot in center */}
        <AiraRobot size={200} />
      </div>
    </div>
  );
};
