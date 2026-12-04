import React, { useState } from 'react';
import { Conversation } from '../types';
import {
  MessageSquare,
  Plus,
  Trash2,
  Menu,
  LayoutDashboard,
  CheckSquare,
  Calendar,
  FileText,
  Blocks,
  Sliders,
  Moon,
  Sun,
  User,
  ShieldCheck,
  Bot,
} from 'lucide-react';

export interface SidebarProps {
  conversations: Conversation[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onNewChat: () => void;
  onDelete: (id: string, e: React.MouseEvent) => void;
  onOpenSettings?: () => void;
  isCollapsed?: boolean;
  onToggleCollapse?: () => void;
  isMobileOpen?: boolean;
  onCloseMobile?: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  conversations,
  activeId,
  onSelect,
  onNewChat,
  onDelete,
  onOpenSettings,
  isCollapsed = false,
  onToggleCollapse,
  isMobileOpen = false,
  onCloseMobile,
}) => {
  const [activeTab, setActiveTab] = useState<'chat' | 'dashboard' | 'tasks' | 'calendar' | 'notes' | 'integrations' | 'settings'>('chat');
  const [isDarkMode, setIsDarkMode] = useState<boolean>(true);

  const navItems = [
    { id: 'chat', label: 'Chat', icon: <MessageSquare size={18} /> },
    { id: 'dashboard', label: 'Dashboard', icon: <LayoutDashboard size={18} /> },
    { id: 'tasks', label: 'Tasks', icon: <CheckSquare size={18} /> },
    { id: 'calendar', label: 'Calendar', icon: <Calendar size={18} /> },
    { id: 'notes', label: 'Notes', icon: <FileText size={18} /> },
    { id: 'integrations', label: 'Integrations', icon: <Blocks size={18} /> },
    { id: 'settings', label: 'Settings', icon: <Sliders size={18} /> },
  ];

  const handleNavClick = (id: string) => {
    setActiveTab(id as any);
    if (id === 'settings' && onOpenSettings) {
      onOpenSettings();
    }
    if (onCloseMobile) {
      onCloseMobile();
    }
  };

  const toggleTheme = () => {
    setIsDarkMode((prev) => !prev);
    if (typeof document !== 'undefined') {
      document.documentElement.setAttribute('data-theme', isDarkMode ? 'light' : 'dark');
    }
  };

  return (
    <>
      {/* Mobile Backdrop */}
      {isMobileOpen && (
        <div className="mobile-drawer-backdrop" onClick={onCloseMobile} />
      )}

      <aside className={`sidebar ${isCollapsed ? 'collapsed' : ''} ${isMobileOpen ? 'mobile-open' : ''}`}>
        {/* Sidebar Header: Brand & Hamburger Toggle */}
        <div className="sidebar-header">
          <div className="sidebar-brand-row">
            <div className="brand-logo-glow">
              <Bot size={22} className="text-cyan brand-icon-spin" />
            </div>
            {!isCollapsed && <span className="brand-title">Aira AI</span>}
          </div>

          <button
            type="button"
            className="hamburger-btn"
            onClick={onToggleCollapse}
            title={isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-label="Toggle sidebar collapse"
          >
            <Menu size={18} />
          </button>
        </div>

        {/* Navigation Menu */}
        <nav className="sidebar-nav-list" aria-label="Main Navigation">
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`sidebar-nav-btn ${activeTab === item.id ? 'active' : ''}`}
              onClick={() => handleNavClick(item.id)}
              title={isCollapsed ? item.label : undefined}
            >
              <span className="nav-btn-icon">{item.icon}</span>
              {!isCollapsed && <span className="nav-btn-label">{item.label}</span>}
            </button>
          ))}
        </nav>

        {/* Action Button: New Chat */}
        <div className="sidebar-action-wrap">
          <button
            type="button"
            className="new-chat-btn"
            onClick={onNewChat}
            title="Start New Chat"
            aria-label="New Chat"
          >
            <Plus size={16} />
            {!isCollapsed && <span>New Chat</span>}
          </button>
        </div>

        {/* Conversation List */}
        {!isCollapsed && (
          <div className="conversation-section-header">
            <span>Recent Chats</span>
            <span className="conv-count">{conversations.length}</span>
          </div>
        )}

        <div className="conversation-list">
          {conversations.map((conv) => (
            <div
              key={conv.id}
              className={`conversation-item ${activeId === conv.id ? 'active' : ''}`}
              onClick={() => {
                onSelect(conv.id);
                if (onCloseMobile) onCloseMobile();
              }}
              title={conv.title}
            >
              <MessageSquare size={15} className="conv-icon" />
              {!isCollapsed && <span className="conversation-title">{conv.title}</span>}
              {!isCollapsed && (
                <button
                  type="button"
                  className="delete-conv-btn"
                  title="Delete conversation"
                  aria-label="Delete conversation"
                  onClick={(e) => onDelete(conv.id, e)}
                >
                  <Trash2 size={13} />
                </button>
              )}
            </div>
          ))}
        </div>

        {/* Footer: Theme Toggle & User Profile Card */}
        <div className="sidebar-footer">
          {/* Dark/Light Mode Toggle */}
          <div className="theme-toggle-container">
            {!isCollapsed && <span className="theme-text">Dark Mode</span>}
            <button
              type="button"
              className="theme-toggle-switch"
              onClick={toggleTheme}
              title={isDarkMode ? 'Switch to Light' : 'Switch to Dark'}
              aria-label="Toggle theme mode"
            >
              <div className={`theme-switch-knob ${isDarkMode ? 'dark' : 'light'}`}>
                {isDarkMode ? <Moon size={12} className="text-cyan" /> : <Sun size={12} className="text-amber" />}
              </div>
            </button>
          </div>

          {/* User Profile Card */}
          <div className="user-profile-card">
            <div className="user-avatar-badge">
              <User size={16} className="text-cyan" />
              <span className="user-status-dot online" />
            </div>
            {!isCollapsed && (
              <div className="user-details">
                <span className="user-name">Admin User</span>
                <span className="user-security-tag">
                  <ShieldCheck size={11} className="text-emerald" />
                  <span>Local Offline</span>
                </span>
              </div>
            )}
          </div>
        </div>
      </aside>
    </>
  );
};
