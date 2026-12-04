import React from 'react';
import { Cpu, ChevronDown, AlertTriangle, Loader2 } from 'lucide-react';

interface ModelSelectorProps {
  models: string[];
  selectedModel: string | null;
  onSelectModel: (model: string) => void;
  isLoading: boolean;
  error: string | null;
  disabled?: boolean;
}

export const ModelSelector: React.FC<ModelSelectorProps> = ({
  models,
  selectedModel,
  onSelectModel,
  isLoading,
  error,
  disabled = false,
}) => {
  if (isLoading) {
    return (
      <div className="model-selector-container loading" data-testid="model-selector-loading">
        <Loader2 size={13} className="spin-icon" />
        <span className="model-selector-text">Discovering models...</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="model-selector-container error" title={error} data-testid="model-selector-error">
        <AlertTriangle size={13} color="#f59e0b" />
        <span className="model-selector-text">Model discovery offline</span>
      </div>
    );
  }

  if (!models || models.length === 0) {
    return (
      <div
        className="model-selector-container empty"
        title="No local models discovered in Ollama storage."
        data-testid="model-selector-empty"
      >
        <Cpu size={13} color="#94a3b8" />
        <span className="model-selector-text">No local models found</span>
      </div>
    );
  }

  return (
    <div className="model-selector-container active" data-testid="model-selector">
      <Cpu size={13} className="model-icon text-cyan" />
      <div className="select-wrapper">
        <select
          className="model-select"
          value={selectedModel || ''}
          onChange={(e) => onSelectModel(e.target.value)}
          disabled={disabled}
          data-testid="model-dropdown"
          aria-label="Select AI Model"
        >
          {models.map((modelName) => (
            <option key={modelName} value={modelName}>
              {modelName}
            </option>
          ))}
        </select>
        <ChevronDown size={11} className="select-arrow" />
      </div>
    </div>
  );
};
