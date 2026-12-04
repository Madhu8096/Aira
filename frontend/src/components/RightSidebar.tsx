import React, { useState } from 'react';
import {
  Plus,
  CheckCircle2,
  Circle,
  ChevronDown,
  Cpu,
  Mic,
  Volume2,
  Database,
} from 'lucide-react';

interface RightSidebarProps {
  backendOnline: boolean | null;
  selectedModel: string | null;
}

export const RightSidebar: React.FC<RightSidebarProps> = ({
  backendOnline,
  selectedModel,
}) => {
  const [integrationTab, setIntegrationTab] = useState<'apps' | 'system'>('apps');

  // Integrations icon grid from IMAGE 1
  const appIntegrations = [
    { id: 'slack', name: 'Slack', color: '#ec4899', iconLetter: 'S' },
    { id: 'whatsapp', name: 'WhatsApp', color: '#22c55e', iconLetter: 'W' },
    { id: 'gmail', name: 'Gmail', color: '#ef4444', iconLetter: 'M' },
    { id: 'notion', name: 'Notion', color: '#38bdf8', iconLetter: 'N' },
    { id: 'twitter', name: 'Twitter/X', color: '#0ea5e9', iconLetter: '𝕏' },
    { id: 'instagram', name: 'Instagram', color: '#f43f5e', iconLetter: 'I' },
    { id: 'linkedin', name: 'LinkedIn', color: '#0284c7', iconLetter: 'in' },
  ];

  // Card 2: Today's Tasks
  const [tasks, setTasks] = useState([
    { id: 1, title: 'Finalize quarterly architecture audit', time: '10:00 AM', completed: true },
    { id: 2, title: 'Verify offline STT & TTS serialization', time: '11:30 AM', completed: true },
    { id: 3, title: 'Configure wake-word ring buffer', time: '02:00 PM', completed: false },
    { id: 4, title: 'Team design review & presentation', time: '04:30 PM', completed: false },
  ]);

  const toggleTask = (id: number) => {
    setTasks((prev) =>
      prev.map((t) => (t.id === id ? { ...t, completed: !t.completed } : t))
    );
  };

  const completedCount = tasks.filter((t) => t.completed).length;
  const progressPct = Math.round((completedCount / tasks.length) * 100);

  // Card 3: Productivity Timeframe Filter
  const [timeRange, setTimeRange] = useState<'Today' | 'Week' | 'Month'>('Today');

  return (
    <aside className="right-sidebar">
      {/* ========================================================================= */}
      {/* CARD 1: INTEGRATIONS                                                      */}
      {/* ========================================================================= */}
      <div className="right-panel-card">
        <div className="panel-card-header">
          <div className="header-title-group">
            <span className="card-main-title">Integrations</span>
            <span className="card-sub-pill">PREVIEW</span>
          </div>
          <div className="header-tab-switch">
            <button
              type="button"
              className={`tab-btn ${integrationTab === 'apps' ? 'active' : ''}`}
              onClick={() => setIntegrationTab('apps')}
            >
              Apps
            </button>
            <button
              type="button"
              className={`tab-btn ${integrationTab === 'system' ? 'active' : ''}`}
              onClick={() => setIntegrationTab('system')}
            >
              System
            </button>
          </div>
        </div>

        {integrationTab === 'apps' ? (
          <div className="integrations-grid-content">
            <div className="app-icons-grid">
              {appIntegrations.map((app) => (
                <div key={app.id} className="app-icon-item" title={`${app.name} (Preview)`}>
                  <div
                    className="app-icon-bubble"
                    style={{ backgroundColor: `${app.color}20`, borderColor: `${app.color}50` }}
                  >
                    <span className="app-icon-glyph" style={{ color: app.color }}>
                      {app.iconLetter}
                    </span>
                  </div>
                  <span className="app-name-label">{app.name}</span>
                </div>
              ))}

              {/* Add New Integration Action */}
              <div className="app-icon-item add-new" title="Connect New Integration">
                <div className="app-icon-bubble add-bubble">
                  <Plus size={16} className="text-cyan" />
                </div>
                <span className="app-name-label text-cyan">Add New</span>
              </div>
            </div>
            <div className="integration-disclaimer">
              <span>* Planned app integrations. Local backend: {backendOnline ? 'Online' : 'Offline'}</span>
            </div>
          </div>
        ) : (
          /* Live technical backend integrations detail view */
          <div className="system-integrations-list">
            <div className="system-int-row">
              <div className="int-label">
                <Cpu size={14} className="text-blue" />
                <span>Ollama LLM</span>
              </div>
              <span className="int-status-badge active">
                {selectedModel ? selectedModel.split(':')[0] : 'Connected'}
              </span>
            </div>
            <div className="system-int-row">
              <div className="int-label">
                <Mic size={14} className="text-cyan" />
                <span>Faster-Whisper STT</span>
              </div>
              <span className="int-status-badge active">base.int8 Ready</span>
            </div>
            <div className="system-int-row">
              <div className="int-label">
                <Volume2 size={14} className="text-purple" />
                <span>Piper & eSpeak TTS</span>
              </div>
              <span className="int-status-badge active">3 Languages</span>
            </div>
            <div className="system-int-row">
              <div className="int-label">
                <Database size={14} className="text-emerald" />
                <span>SQLite Database</span>
              </div>
              <span className="int-status-badge active">WAL Mode</span>
            </div>
          </div>
        )}
      </div>

      {/* ========================================================================= */}
      {/* CARD 2: TODAY'S TASKS                                                     */}
      {/* ========================================================================= */}
      <div className="right-panel-card">
        <div className="panel-card-header">
          <div className="header-title-group">
            <span className="card-main-title">Today's Tasks</span>
          </div>
          <button type="button" className="view-all-link" title="View all scheduled tasks">
            <span>View All</span>
          </button>
        </div>

        {/* Task List */}
        <div className="tasks-card-list">
          {tasks.map((task) => (
            <div
              key={task.id}
              className={`task-row-item ${task.completed ? 'completed' : ''}`}
              onClick={() => toggleTask(task.id)}
            >
              <div className="task-checkbox-wrap">
                {task.completed ? (
                  <CheckCircle2 size={17} className="check-icon text-cyan" />
                ) : (
                  <Circle size={17} className="check-icon text-muted" />
                )}
              </div>
              <div className="task-text-group">
                <span className="task-title-text">{task.title}</span>
                <span className="task-time-text">{task.time}</span>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* ========================================================================= */}
      {/* CARD 3: PRODUCTIVITY                                                      */}
      {/* ========================================================================= */}
      <div className="right-panel-card">
        <div className="panel-card-header">
          <div className="header-title-group">
            <span className="card-main-title">Productivity</span>
            <span className="card-sub-pill">PREVIEW</span>
          </div>
          {/* Time range selector dropdown */}
          <div
            className="time-range-pill"
            onClick={() => {
              setTimeRange((prev) => (prev === 'Today' ? 'Week' : prev === 'Week' ? 'Month' : 'Today'));
            }}
            title="Toggle time range"
          >
            <span>{timeRange}</span>
            <ChevronDown size={12} />
          </div>
        </div>

        <div className="productivity-card-body">
          {/* Circular Completion Gauge */}
          <div className="productivity-gauge-wrap">
            <svg className="productivity-gauge-svg" viewBox="0 0 100 100">
              <circle
                cx="50"
                cy="50"
                r="40"
                className="gauge-track-bg"
                strokeWidth="7"
              />
              <circle
                cx="50"
                cy="50"
                r="40"
                className="gauge-progress-fill"
                strokeWidth="7"
                strokeDasharray={`${(progressPct * 251.2) / 100} 251.2`}
              />
            </svg>
            <div className="gauge-center-stat">
              <span className="gauge-pct-number">{progressPct}%</span>
              <span className="gauge-label-caption">Completed</span>
            </div>
          </div>

          {/* Productivity Metric Stats */}
          <div className="productivity-metrics-list">
            <div className="metric-stat-box">
              <span className="metric-box-val text-cyan">{completedCount}/{tasks.length}</span>
              <span className="metric-box-lbl">Tasks Done</span>
            </div>
            <div className="metric-stat-box">
              <span className="metric-box-val text-blue">4.5h</span>
              <span className="metric-box-lbl">Focus Time</span>
            </div>
            <div className="metric-stat-box">
              <span className="metric-box-val text-emerald">85%</span>
              <span className="metric-box-lbl">Efficiency</span>
            </div>
          </div>
        </div>
      </div>
    </aside>
  );
};
