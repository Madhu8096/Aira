import React, { useEffect, useState } from 'react';
import {
  ShieldCheck,
  X,
  Sparkles,
  AlertTriangle,
} from 'lucide-react';

export interface WakeWordSettings {
  enabled: boolean;
  sensitivity: 'low' | 'balanced' | 'high';
  chimeOnTrigger: boolean;
  isMuted: boolean;
}

interface WakeWordModalProps {
  isOpen: boolean;
  settings: WakeWordSettings;
  onClose: () => void;
  onSave: (settings: WakeWordSettings) => void;
}

export const WakeWordModal: React.FC<WakeWordModalProps> = ({
  isOpen,
  settings: initialSettings,
  onClose,
  onSave,
}) => {
  const [settings, setSettings] = useState<WakeWordSettings>(initialSettings);

  useEffect(() => {
    if (isOpen) {
      setSettings(initialSettings);
    }
  }, [isOpen, initialSettings]);

  if (!isOpen) return null;

  const handleToggleEnabled = () => {
    setSettings((prev) => ({ ...prev, enabled: !prev.enabled }));
  };

  const handleToggleChime = () => {
    setSettings((prev) => ({ ...prev, chimeOnTrigger: !prev.chimeOnTrigger }));
  };

  const handleSensitivityChange = (val: 'low' | 'balanced' | 'high') => {
    setSettings((prev) => ({ ...prev, sensitivity: val }));
  };

  const handleSave = () => {
    onSave(settings);
    onClose();
  };

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true">
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        {/* Modal Header */}
        <div className="modal-header">
          <div className="modal-title-group">
            <div className="icon-glow-badge">
              <Sparkles size={20} className="text-cyan" />
            </div>
            <div>
              <h3 className="modal-title">Hands-Free Activation ("Hey Aira")</h3>
              <p className="modal-subtitle">Phase 3 Step 13.7 Privacy-First Wake-Word Architecture</p>
            </div>
          </div>
          <button className="modal-close-btn" onClick={onClose} aria-label="Close settings">
            <X size={18} />
          </button>
        </div>

        {/* Modal Body */}
        <div className="modal-body">
          {/* Privacy & Architecture Guarantee Banner */}
          <div className="privacy-card">
            <div className="privacy-card-header">
              <ShieldCheck size={18} className="text-emerald" />
              <span className="privacy-badge-title">Local Privacy Guarantees</span>
            </div>
            <ul className="privacy-points-list">
              <li>100% on-device processing via openWakeWord ONNX inference.</li>
              <li>Zero audio data, voice clips, or logs sent to external clouds.</li>
              <li>Continuous audio stays in a volatile rolling 2.5s ring buffer (never saved to disk or DB).</li>
              <li>Full voice recording starts strictly after "Hey Aira" confirmation.</li>
              <li>Disabled by default; requires explicit user onboarding consent.</li>
            </ul>
          </div>

          {/* Settings Form */}
          <div className="settings-section">
            {/* Toggle Enable */}
            <div className="setting-row">
              <div className="setting-info">
                <span className="setting-label">Enable Wake-Word Detection</span>
                <span className="setting-hint">Listen locally for the activation phrase "Hey Aira"</span>
              </div>
              <label className="toggle-switch">
                <input
                  type="checkbox"
                  checked={settings.enabled}
                  onChange={handleToggleEnabled}
                  aria-label="Enable wake-word detection"
                />
                <span className="toggle-slider" />
              </label>
            </div>

            {/* Sensitivity */}
            <div className="setting-row">
              <div className="setting-info">
                <span className="setting-label">Detection Sensitivity</span>
                <span className="setting-hint">Higher sensitivity triggers easier but increases false alarms</span>
              </div>
              <div className="sensitivity-selector">
                {(['low', 'balanced', 'high'] as const).map((level) => (
                  <button
                    key={level}
                    type="button"
                    className={`sensitivity-btn ${settings.sensitivity === level ? 'active' : ''}`}
                    onClick={() => handleSensitivityChange(level)}
                    disabled={!settings.enabled}
                  >
                    {level.charAt(0).toUpperCase() + level.slice(1)}
                  </button>
                ))}
              </div>
            </div>

            {/* Sound Chime */}
            <div className="setting-row">
              <div className="setting-info">
                <span className="setting-label">Audible Confirmation Chime</span>
                <span className="setting-hint">Play a subtle tone when "Hey Aira" is detected</span>
              </div>
              <label className="toggle-switch">
                <input
                  type="checkbox"
                  checked={settings.chimeOnTrigger}
                  onChange={handleToggleChime}
                  disabled={!settings.enabled}
                  aria-label="Toggle confirmation chime"
                />
                <span className="toggle-slider" />
              </label>
            </div>
          </div>

          {/* Thermal / Battery Notice */}
          <div className="thermal-notice-box">
            <AlertTriangle size={15} className="text-amber" />
            <span>
              Background listening prevents the CPU from entering deep sleep states, moderately increasing battery drain on portable laptops.
            </span>
          </div>
        </div>

        {/* Modal Footer */}
        <div className="modal-footer">
          <button type="button" className="btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn-primary" onClick={handleSave}>
            Save Preferences
          </button>
        </div>
      </div>
    </div>
  );
};
