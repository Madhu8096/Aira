import React, { useState, useEffect, useRef, useCallback } from 'react';
import { api } from './api/client';
import { Conversation, Message } from './types';
import { Sidebar } from './components/Sidebar';
import { MessageBubble } from './components/MessageBubble';
import { ChatInput } from './components/ChatInput';
import { ModelSelector } from './components/ModelSelector';
import { HeroGreeting } from './components/HeroGreeting';
import { RightSidebar } from './components/RightSidebar';
import { WakeWordModal } from './components/WakeWordModal';
import { useAudioPlayer } from './hooks/useAudioPlayer';
import { useWakeWordListener } from './hooks/useWakeWordListener';
import { AlertCircle, Mic, MicOff, Settings, Menu } from 'lucide-react';
import './styles/app.css';

export const App: React.FC = () => {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Responsive sidebar collapse / mobile drawer state
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState<boolean>(false);
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState<boolean>(false);

  // Model selection state
  const [availableModels, setAvailableModels] = useState<string[]>([]);
  const [selectedModel, setSelectedModel] = useState<string | null>(null);
  const [isModelsLoading, setIsModelsLoading] = useState<boolean>(true);
  const [modelsError, setModelsError] = useState<string | null>(null);

  const AIRA_WAKE_GREETING = 'Hi Madhu! How can I help you?';
  const HANDS_FREE_INITIAL_WAIT_MS = 8000;
  const HANDS_FREE_FOLLOW_UP_WINDOW_MS = 5000;
  const TTS_MAX_SPEAKABLE_CHARS = 1800;

  const buildSpeakableReplyText = (text: string): string => {
    const trimmed = text.trim();
    if (trimmed.length <= TTS_MAX_SPEAKABLE_CHARS) {
      return trimmed;
    }
    const candidate = trimmed.slice(0, TTS_MAX_SPEAKABLE_CHARS);
    const sentenceEnd = Math.max(
      candidate.lastIndexOf('. '),
      candidate.lastIndexOf('! '),
      candidate.lastIndexOf('? '),
      candidate.lastIndexOf('\n')
    );
    if (sentenceEnd >= Math.floor(TTS_MAX_SPEAKABLE_CHARS * 0.5)) {
      return candidate.slice(0, sentenceEnd + 1).trim();
    }
    return candidate.trim();
  };

  // Read saved wake-word preference; startup stays OFF until explicit opt-in AND actual mic permission are verified
  const savedWakeWordPrefRef = useRef<{
    enabled: boolean;
    sensitivity: 'low' | 'balanced' | 'high';
    chimeOnTrigger: boolean;
    isMuted: boolean;
  } | null>(null);

  if (savedWakeWordPrefRef.current === null) {
    const saved = localStorage.getItem('aira_wakeword_settings');
    let parsedPref = {
      enabled: false,
      sensitivity: 'balanced' as 'low' | 'balanced' | 'high',
      chimeOnTrigger: true,
      isMuted: false,
    };
    if (saved) {
      try {
        const parsed = JSON.parse(saved);
        parsedPref = {
          enabled: Boolean(parsed.enabled),
          sensitivity: parsed.sensitivity || 'balanced',
          chimeOnTrigger: parsed.chimeOnTrigger !== undefined ? parsed.chimeOnTrigger : true,
          isMuted: Boolean(parsed.isMuted),
        };
      } catch {
        // fallback to default OFF
      }
    }
    savedWakeWordPrefRef.current = parsedPref;
  }

  // Wake-word state (starts OFF on mount; restored only after permission + real mic capture verification)
  const [wakeWordSettings, setWakeWordSettings] = useState<{
    enabled: boolean;
    sensitivity: 'low' | 'balanced' | 'high';
    chimeOnTrigger: boolean;
    isMuted: boolean;
  }>(() => ({
    enabled: false,
    sensitivity: savedWakeWordPrefRef.current?.sensitivity || 'balanced',
    chimeOnTrigger: savedWakeWordPrefRef.current?.chimeOnTrigger ?? true,
    isMuted: savedWakeWordPrefRef.current?.isMuted ?? false,
  }));
  const [isWakeWordModalOpen, setIsWakeWordModalOpen] = useState<boolean>(false);
  const [isPttRecording, setIsPttRecording] = useState<boolean>(false);
  const [isPttTranscribing, setIsPttTranscribing] = useState<boolean>(false);
  const [isWakeGreetingActive, setIsWakeGreetingActive] = useState<boolean>(false);
  const [isHandsFreeSpeaking, setIsHandsFreeSpeaking] = useState<boolean>(false);
  const [isPttHandoffPending, setIsPttHandoffPending] = useState<boolean>(false);
  const [isWakeWordRecovering, setIsWakeWordRecovering] = useState<boolean>(false);
  const [isWakeWordBackendSynced, setIsWakeWordBackendSynced] = useState<boolean>(false);
  const [syncRetryNonce, setSyncRetryNonce] = useState<number>(0);

  // Pre-fill input from quick actions or suggestion bubbles
  const [prefilledInput, setPrefilledInput] = useState<string>('');

  // In-memory Web Audio TTS player
  const audioPlayer = useAudioPlayer();
  const isHandlingWakeTriggerRef = useRef<boolean>(false);
  const handsFreeAbortRef = useRef<boolean>(false);
  const activeConvIdRef = useRef<string | null>(null);
  const userMutedPrefRef = useRef<boolean>(savedWakeWordPrefRef.current?.isMuted ?? false);
  const wasAutoMutedForPlaybackRef = useRef<boolean>(false);
  const awaitingMicPermissionPromptRef = useRef<boolean>(false);
  const pttHandoffTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const backendOnlineRef = useRef<boolean | null>(null);

  useEffect(() => {
    activeConvIdRef.current = activeConvId;
  }, [activeConvId]);

  useEffect(() => {
    backendOnlineRef.current = backendOnline;
  }, [backendOnline]);

  const clearPttHandoffPending = useCallback(() => {
    if (pttHandoffTimerRef.current) {
      clearTimeout(pttHandoffTimerRef.current);
      pttHandoffTimerRef.current = null;
    }
    setIsPttHandoffPending(false);
  }, []);

  const armPttHandoffPending = useCallback(() => {
    if (pttHandoffTimerRef.current) {
      clearTimeout(pttHandoffTimerRef.current);
      pttHandoffTimerRef.current = null;
    }
    setIsPttHandoffPending(true);
    pttHandoffTimerRef.current = setTimeout(() => {
      pttHandoffTimerRef.current = null;
      console.warn('[AiraWakeWord] Cleared stale isPttHandoffPending lock after 2000ms watchdog timeout');
      setIsPttHandoffPending(false);
    }, 2000);
  }, []);

  useEffect(() => {
    return () => {
      if (pttHandoffTimerRef.current) {
        clearTimeout(pttHandoffTimerRef.current);
        pttHandoffTimerRef.current = null;
      }
    };
  }, []);

  const handleWakeWordTrigger = useCallback(async () => {
    if (isHandlingWakeTriggerRef.current) {
      return;
    }
    isHandlingWakeTriggerRef.current = true;
    handsFreeAbortRef.current = false;
    setIsWakeGreetingActive(true);

    const greetingId = `wake_greeting_${Date.now()}`;
    const nowIso = new Date().toISOString();
    const greetingMsg: Message = {
      id: greetingId,
      conversation_id: activeConvIdRef.current || 'wake-greeting',
      role: 'assistant',
      content: AIRA_WAKE_GREETING,
      status: 'completed',
      created_at: nowIso,
      updated_at: nowIso,
    };

    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (last && last.role === 'assistant' && last.content === AIRA_WAKE_GREETING) {
        return prev;
      }
      return [...prev, greetingMsg];
    });

    let greetingAborted = false;
    try {
      // Speak greeting and wait strictly until playback completes before opening hands-free mic
      const played = await audioPlayer.playAndWait(greetingId, AIRA_WAKE_GREETING, 'en');
      if (handsFreeAbortRef.current) {
        greetingAborted = true;
      } else if (!played) {
        audioPlayer.clearError();
        // Fallback settle delay after chime when TTS audio is unavailable
        await new Promise((r) => setTimeout(r, 250));
      } else {
        // Wait 350ms for speaker reverb / OS audio driver tail to decay before opening mic
        await new Promise((r) => setTimeout(r, 350));
      }
      if (handsFreeAbortRef.current) {
        greetingAborted = true;
      }
    } catch {
      audioPlayer.clearError();
      if (!handsFreeAbortRef.current) {
        await new Promise((r) => setTimeout(r, 250));
      } else {
        greetingAborted = true;
      }
    } finally {
      if (!greetingAborted && !handsFreeAbortRef.current) {
        armPttHandoffPending();
      }
      setIsWakeGreetingActive(false);
      isHandlingWakeTriggerRef.current = false;
    }

    if (greetingAborted || handsFreeAbortRef.current) {
      clearPttHandoffPending();
      return;
    }

    // Handoff to hands-free voice capture AFTER greeting completes
    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('aira-trigger-voice-recording', {
          detail: {
            source: 'hands_free',
            initialSilenceTimeoutMs: HANDS_FREE_INITIAL_WAIT_MS,
          },
        })
      );
    }
  }, [armPttHandoffPending, audioPlayer, clearPttHandoffPending]);

  const isPermanentWakeError = (err: string) =>
    /permission|denied|not allowed|revoked|not supported|no microphone|notfound|sample rate|worklet|track ended|resume audiocontext/i.test(
      err
    );

  const handleWakeWordRecoverableError = useCallback((err: string) => {
    console.warn('[AiraWakeWord] Recoverable wake-word transport error; holding opt-in enabled for auto-recovery', {
      err,
      backendOnline: backendOnlineRef.current,
    });
    setIsWakeWordRecovering(true);
    setIsWakeWordBackendSynced(false);
    setErrorMessage(err);
  }, []);

  const handleWakeWordError = useCallback(
    (err: string) => {
      if (!isPermanentWakeError(err)) {
        handleWakeWordRecoverableError(err);
        return;
      }

      console.warn('[AiraWakeWord] Permanent permission/hardware wake-word error; disabling Wake Word', { err });
      setErrorMessage(err);
      setIsWakeWordRecovering(false);
      setIsWakeWordBackendSynced(false);
      wasAutoMutedForPlaybackRef.current = false;

      setWakeWordSettings((prev) => {
        if (!prev.enabled) return prev;
        const persistedNext = {
          ...prev,
          enabled: false,
          isMuted: userMutedPrefRef.current,
        };
        if (/permission|denied|not allowed|revoked/i.test(err)) {
          localStorage.setItem('aira_wakeword_settings', JSON.stringify(persistedNext));
        }
        return persistedNext;
      });

      if (backendOnlineRef.current === true) {
        api.toggleWakeWord({ enabled: false }).catch(() => {});
      }
    },
    [handleWakeWordRecoverableError]
  );

  // Continuous background wake-word listener (gated on backendOnline + config sync,
  // and paused with released hardware tracks during hands-free turns, transcribing & PTT)
  const wakeWordListener = useWakeWordListener({
    enabled: wakeWordSettings.enabled,
    isMuted: wakeWordSettings.isMuted,
    paused:
      backendOnline !== true ||
      !isWakeWordBackendSynced ||
      isWakeWordRecovering ||
      isPttRecording ||
      isPttTranscribing ||
      isWakeGreetingActive ||
      isHandsFreeSpeaking ||
      isPttHandoffPending ||
      isStreaming,
    chimeEnabled: wakeWordSettings.chimeOnTrigger,
    sensitivity: wakeWordSettings.sensitivity,
    onTrigger: handleWakeWordTrigger,
    onError: handleWakeWordError,
    onRecoverableError: handleWakeWordRecoverableError,
  });

  // Restore saved Wake Word preference ONLY if previously enabled AND actual mic permission is verified.
  // Also watches Permissions API changes from 'prompt' -> 'granted'/'denied' for automatic recovery.
  const verifyAndRestoreWakeWord = useCallback(async (isCancelledCheck?: () => boolean) => {
    const savedRaw = localStorage.getItem('aira_wakeword_settings');
    let savedPref = savedWakeWordPrefRef.current;
    if (savedRaw) {
      try {
        const parsed = JSON.parse(savedRaw);
        savedPref = {
          enabled: Boolean(parsed.enabled),
          sensitivity: parsed.sensitivity || 'balanced',
          chimeOnTrigger: parsed.chimeOnTrigger !== undefined ? parsed.chimeOnTrigger : true,
          isMuted: Boolean(parsed.isMuted),
        };
      } catch {
        // preserve ref fallback
      }
    }
    if (!savedPref?.enabled) {
      awaitingMicPermissionPromptRef.current = false;
      return;
    }

    try {
      if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
        if (!isCancelledCheck?.()) {
          setErrorMessage('Microphone capture is not available. Wake-word listening remains Off.');
        }
        return;
      }

      if (navigator.permissions?.query) {
        try {
          const permStatus = await navigator.permissions.query({
            name: 'microphone' as PermissionName,
          });
          if (isCancelledCheck?.()) return;
          console.info('[AiraWakeWord] Startup microphone permission state', { state: permStatus.state });

          if (permStatus.state === 'denied') {
            awaitingMicPermissionPromptRef.current = false;
            const disabledPref = { ...savedPref, enabled: false, isMuted: userMutedPrefRef.current };
            localStorage.setItem('aira_wakeword_settings', JSON.stringify(disabledPref));
            setWakeWordSettings(disabledPref);
            setErrorMessage(
              'Microphone permission was denied or revoked. Wake-word listening remains Off.'
            );
            return;
          }
          if (permStatus.state === 'prompt') {
            awaitingMicPermissionPromptRef.current = true;
            setErrorMessage(
              'Microphone permission has not been granted yet. Enable "Hey Aira" in Settings or use the microphone button to grant access.'
            );
            return;
          }
        } catch {
          // Fall through to actual getUserMedia permission check when Permissions API is unsupported
        }
      }

      // Verify actual OS/WebView2 microphone capture permission and release test tracks immediately
      const testStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      testStream.getTracks().forEach((track) => {
        try {
          track.stop();
        } catch {
          // ignore
        }
      });

      if (isCancelledCheck?.()) return;

      awaitingMicPermissionPromptRef.current = false;
      userMutedPrefRef.current = Boolean(savedPref.isMuted);
      wasAutoMutedForPlaybackRef.current = false;
      setWakeWordSettings({
        ...savedPref,
        isMuted: userMutedPrefRef.current,
      });
      setErrorMessage((prev) =>
        prev && /Microphone permission|Microphone device/i.test(prev) ? null : prev
      );
      console.info('[AiraWakeWord] Verified microphone permission; Wake Word opt-in restored');
    } catch (err: any) {
      if (isCancelledCheck?.()) return;
      awaitingMicPermissionPromptRef.current = false;
      const disabledPref = { ...savedPref, enabled: false, isMuted: userMutedPrefRef.current };
      localStorage.setItem('aira_wakeword_settings', JSON.stringify(disabledPref));
      setWakeWordSettings(disabledPref);
      const reason =
        err?.name === 'NotAllowedError' || err?.name === 'PermissionDeniedError'
          ? 'Microphone permission was revoked or denied. Wake-word listening remains Off.'
          : 'Microphone device is unavailable. Wake-word listening remains Off.';
      setErrorMessage(reason);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    let permStatusObj: PermissionStatus | null = null;

    const handlePermissionChange = () => {
      if (cancelled || !permStatusObj) return;
      console.info('[AiraWakeWord] Microphone permission changed', { state: permStatusObj.state });
      if (permStatusObj.state === 'granted') {
        void verifyAndRestoreWakeWord(() => cancelled);
      } else if (permStatusObj.state === 'denied') {
        handleWakeWordError('Microphone permission was revoked or denied. Wake-word listening remains Off.');
      }
    };

    const initPermissionMonitor = async () => {
      await verifyAndRestoreWakeWord(() => cancelled);
      if (cancelled || typeof navigator === 'undefined' || !navigator.permissions?.query) {
        return;
      }
      try {
        permStatusObj = await navigator.permissions.query({
          name: 'microphone' as PermissionName,
        });
        if (!cancelled && permStatusObj) {
          if (typeof permStatusObj.addEventListener === 'function') {
            permStatusObj.addEventListener('change', handlePermissionChange);
          } else {
            permStatusObj.onchange = handlePermissionChange;
          }
        }
      } catch {
        // Permissions API unavailable
      }
    };

    void initPermissionMonitor();

    return () => {
      cancelled = true;
      if (permStatusObj) {
        if (typeof permStatusObj.removeEventListener === 'function') {
          permStatusObj.removeEventListener('change', handlePermissionChange);
        } else {
          permStatusObj.onchange = null;
        }
      }
    };
  }, [handleWakeWordError, verifyAndRestoreWakeWord]);

  const abortControllerRef = useRef<AbortController | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  const wakeWordSettingsRef = useRef(wakeWordSettings);
  useEffect(() => {
    wakeWordSettingsRef.current = wakeWordSettings;
  }, [wakeWordSettings]);

  const wasBackendWakeWordEnabledRef = useRef<boolean>(false);

  // Synchronize React Wake Word configuration & auto-recovery whenever backend becomes ready
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;

    if (backendOnline !== true) {
      if (backendOnline === false) {
        console.info('[AiraWakeWord] Backend readiness is offline; pausing wake-word listener');
      }
      setIsWakeWordBackendSynced(false);
      return;
    }

    if (isWakeWordRecovering) {
      console.info('[AiraWakeWord] Scheduling wake-word recovery check with online backend');
      timer = setTimeout(async () => {
        if (cancelled) return;
        try {
          await api.checkHealth();
          if (!cancelled) {
            setIsWakeWordRecovering(false);
            setErrorMessage((prev) =>
              prev && /sidecar|ipc|tcp|socket|endpoint|disconnected|timeout/i.test(prev) ? null : prev
            );
            console.info('[AiraWakeWord] Wake-word transport recovery check passed; re-syncing');
          }
        } catch {
          if (!cancelled) {
            setSyncRetryNonce((n) => n + 1);
          }
        }
      }, 1500);

      return () => {
        cancelled = true;
        if (timer) clearTimeout(timer);
      };
    }

    const syncConfig = async () => {
      if (!wakeWordSettings.enabled) {
        setIsWakeWordBackendSynced(false);
        if (wasBackendWakeWordEnabledRef.current) {
          wasBackendWakeWordEnabledRef.current = false;
          api
            .updateWakeWordConfig({
              enabled: false,
              sensitivity: wakeWordSettings.sensitivity,
              is_muted: userMutedPrefRef.current,
              chime_enabled: wakeWordSettings.chimeOnTrigger,
            })
            .catch(() => {});
        }
        return;
      }

      try {
        const status = await api.updateWakeWordConfig({
          enabled: true,
          sensitivity: wakeWordSettings.sensitivity,
          is_muted: wakeWordSettings.isMuted,
          chime_enabled: wakeWordSettings.chimeOnTrigger,
        });
        if (cancelled) return;
        wasBackendWakeWordEnabledRef.current = true;
        setIsWakeWordBackendSynced(true);
        setErrorMessage((prev) =>
          prev && /sidecar|ipc|tcp|socket|endpoint|disconnected|timeout/i.test(prev) ? null : prev
        );
        console.info('[AiraWakeWord] Backend config synchronized', {
          state: status?.state,
          engine_type: status?.engine_type,
          threshold: status?.threshold,
          is_muted: status?.is_muted,
        });
      } catch (err: any) {
        if (cancelled) return;
        setIsWakeWordBackendSynced(false);
        console.warn('[AiraWakeWord] Failed to sync wake-word config with backend; retrying', {
          error: err?.message || String(err),
        });
        timer = setTimeout(() => {
          if (!cancelled) {
            setSyncRetryNonce((n) => n + 1);
          }
        }, 1500);
      }
    };

    void syncConfig();

    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [
    backendOnline,
    isWakeWordRecovering,
    syncRetryNonce,
    wakeWordSettings.enabled,
    wakeWordSettings.sensitivity,
    wakeWordSettings.isMuted,
    wakeWordSettings.chimeOnTrigger,
  ]);

  // Initial load & resilient backend recovery: health, conversations, and model discovery
  useEffect(() => {
    let isCancelled = false;
    let pollTimer: ReturnType<typeof setInterval> | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let hasLoadedInitialData = false;

    const loadBackendState = async (): Promise<boolean> => {
      try {
        await api.checkHealth();
        if (isCancelled) return true;
        setBackendOnline(true);

        if (!hasLoadedInitialData) {
          const list = await api.listConversations();
          if (isCancelled) return true;
          setConversations(list);

          setIsModelsLoading(true);
          try {
            const modelsData = await api.getModels();
            if (isCancelled) return true;
            setAvailableModels(modelsData.models || []);
            if (modelsData.models && modelsData.models.length > 0) {
              if (modelsData.current_default && modelsData.models.includes(modelsData.current_default)) {
                setSelectedModel(modelsData.current_default);
              } else {
                setSelectedModel(modelsData.models[0]);
              }
            } else if (modelsData.current_default) {
              setSelectedModel(modelsData.current_default);
            }
            setModelsError(null);
          } catch (err: any) {
            if (!isCancelled) {
              setModelsError(err.message || 'Failed to discover models');
            }
          } finally {
            if (!isCancelled) {
              setIsModelsLoading(false);
            }
          }

          hasLoadedInitialData = true;
        }
        return true;
      } catch {
        if (!isCancelled) {
          setBackendOnline(false);
          setIsModelsLoading(false);
        }
        return false;
      }
    };

    const bootstrapWithRetry = async (attempt = 0) => {
      const ok = await loadBackendState();
      if (isCancelled) return;
      if (!ok && attempt < 20) {
        retryTimer = setTimeout(() => {
          bootstrapWithRetry(attempt + 1);
        }, 750);
      }
    };

    bootstrapWithRetry(0);

    // Periodic health check keeps Online/Offline accurate and recovers cleanly after transient delays
    pollTimer = setInterval(() => {
      loadBackendState();
    }, 5000);

    return () => {
      isCancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
      if (pollTimer) clearInterval(pollTimer);
    };
  }, []);

  // Fetch messages when conversation changes
  useEffect(() => {
    audioPlayer.stop();
    if (!activeConvId) {
      setMessages([]);
      return;
    }

    const loadMessages = async () => {
      try {
        const msgs = await api.listMessages(activeConvId);
        setMessages(msgs);
        setErrorMessage(null);
      } catch (err: any) {
        setErrorMessage(err.message || 'Failed to load messages');
      }
    };
    loadMessages();
  }, [activeConvId]);

  const handleNewChat = () => {
    // Switching to a fresh new conversation: clear active ID and messages so Hero appears
    setActiveConvId(null);
    setMessages([]);
    setErrorMessage(null);
    setPrefilledInput('');
  };

  const handleDeleteConversation = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await api.deleteConversation(id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (activeConvId === id) {
        const remaining = conversations.filter((c) => c.id !== id);
        setActiveConvId(remaining.length > 0 ? remaining[0].id : null);
      }
    } catch (err: any) {
      setErrorMessage(err.message || 'Failed to delete conversation');
    }
  };

  const speakReplyAndStartFollowUp = useCallback(
    async (messageId: string, replyContent: string) => {
      const speakable = buildSpeakableReplyText(replyContent);
      if (!speakable || handsFreeAbortRef.current) {
        setIsHandsFreeSpeaking(false);
        return;
      }

      setIsHandsFreeSpeaking(true);
      let completedNormally = false;
      try {
        completedNormally = await audioPlayer.playAndWait(messageId, speakable, 'en');
      } catch {
        audioPlayer.clearError();
        completedNormally = false;
      }

      if (!completedNormally || handsFreeAbortRef.current) {
        setIsHandsFreeSpeaking(false);
        clearPttHandoffPending();
        return;
      }

      // Wait briefly for speaker echo decay before opening the 5-second follow-up window
      await new Promise((r) => setTimeout(r, 350));
      if (handsFreeAbortRef.current) {
        setIsHandsFreeSpeaking(false);
        clearPttHandoffPending();
        return;
      }

      armPttHandoffPending();
      setIsHandsFreeSpeaking(false);

      if (typeof window !== 'undefined') {
        window.dispatchEvent(
          new CustomEvent('aira-trigger-voice-recording', {
            detail: {
              source: 'hands_free',
              initialSilenceTimeoutMs: HANDS_FREE_FOLLOW_UP_WINDOW_MS,
            },
          })
        );
      }
    },
    [armPttHandoffPending, audioPlayer, clearPttHandoffPending]
  );

  const handleSendMessage = async (text: string, options?: { fromHandsFree?: boolean }) => {
    const isHandsFreeTurn = Boolean(options?.fromHandsFree);
    handsFreeAbortRef.current = false;
    clearPttHandoffPending();
    audioPlayer.stop();
    let currentConvId = activeConvId;

    if (!currentConvId) {
      try {
        const conv = await api.createConversation({
          title: text.length > 30 ? text.slice(0, 30) + '...' : text,
        });
        setConversations((prev) => [conv, ...prev]);
        setActiveConvId(conv.id);
        currentConvId = conv.id;
      } catch (err: any) {
        setErrorMessage(err.message || 'Failed to create conversation');
        return;
      }
    }

    const clientMsgId = `client_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;

    // Optimistically add user message
    const userMsg: Message = {
      id: `temp_user_${Date.now()}`,
      conversation_id: currentConvId,
      client_message_id: clientMsgId,
      role: 'user',
      content: text,
      status: 'completed',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    setMessages((prev) => [...prev, userMsg]);
    setIsStreaming(true);
    setErrorMessage(null);
    setPrefilledInput('');

    abortControllerRef.current = new AbortController();

    try {
      await api.streamChat(
        currentConvId,
        {
          content: text,
          client_message_id: clientMsgId,
          model: selectedModel || undefined,
        },
        {
          onStart: (data) => {
            const assistantMsg: Message = {
              id: data.assistant_message_id,
              conversation_id: currentConvId!,
              role: 'assistant',
              content: '',
              status: 'streaming',
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
            };
            setMessages((prev) => [...prev, assistantMsg]);
          },
          onDelta: (data) => {
            setMessages((prev) =>
              prev.map((msg) =>
                msg.id === data.assistant_message_id
                  ? { ...msg, content: msg.content + data.delta }
                  : msg
              )
            );
          },
          onComplete: (data) => {
            setMessages((prev) =>
              prev.map((msg) =>
                msg.id === data.assistant_message_id
                  ? { ...msg, content: data.content, status: 'completed' }
                  : msg
              )
            );
            setIsStreaming(false);
            if (isHandsFreeTurn && !handsFreeAbortRef.current) {
              void speakReplyAndStartFollowUp(data.assistant_message_id, data.content);
            }
          },
          onError: (data) => {
            setMessages((prev) =>
              prev.map((msg) =>
                msg.id === data.assistant_message_id
                  ? { ...msg, status: 'failed' }
                  : msg
              )
            );
            setErrorMessage(data.error || 'AI generation failed');
            setIsStreaming(false);
          },
        },
        abortControllerRef.current.signal
      );
    } catch (err: any) {
      if (err.name !== 'AbortError') {
        setErrorMessage(err.message || 'Streaming failed');
      }
      setIsStreaming(false);
    }
  };

  const handleAutoSubmitTranscript = (transcript: string) => {
    clearPttHandoffPending();
    setIsPttTranscribing(false);
    void handleSendMessage(transcript, { fromHandsFree: true });
  };

  const handleHandsFreeSessionEnd = () => {
    clearPttHandoffPending();
    setIsPttRecording(false);
    setIsPttTranscribing(false);
    setIsHandsFreeSpeaking(false);
  };

  const handleStop = () => {
    handsFreeAbortRef.current = true;
    setIsHandsFreeSpeaking(false);
    setIsPttTranscribing(false);
    clearPttHandoffPending();
    audioPlayer.stop();
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      setIsStreaming(false);
    }
  };

  // Acoustic feedback lockout: Mute wake-word during TTS playback, resume after 350ms hysteresis delay
  useEffect(() => {
    let resumeTimeout: any = null;

    const handlePlaybackStart = () => {
      if (resumeTimeout) {
        clearTimeout(resumeTimeout);
        resumeTimeout = null;
      }
      const cur = wakeWordSettingsRef.current;
      if (cur.enabled && !cur.isMuted) {
        wasAutoMutedForPlaybackRef.current = true;
        setWakeWordSettings((prev) =>
          prev.enabled && !prev.isMuted ? { ...prev, isMuted: true } : prev
        );
        if (backendOnlineRef.current === true) {
          api.toggleWakeWord({ is_muted: true }).catch(() => {});
        }
      }
    };

    const handlePlaybackStop = () => {
      if (resumeTimeout) {
        clearTimeout(resumeTimeout);
        resumeTimeout = null;
      }
      if (!wasAutoMutedForPlaybackRef.current) {
        return;
      }
      // 350ms acoustic hysteresis decay delay before resuming wake-word listening
      resumeTimeout = setTimeout(() => {
        if (!wasAutoMutedForPlaybackRef.current) return;
        wasAutoMutedForPlaybackRef.current = false;
        const targetMuted = userMutedPrefRef.current;
        setWakeWordSettings((prev) =>
          prev.isMuted !== targetMuted ? { ...prev, isMuted: targetMuted } : prev
        );
        if (backendOnlineRef.current === true) {
          api.toggleWakeWord({ is_muted: targetMuted }).catch(() => {});
        }
        resumeTimeout = null;
      }, 350);
    };

    const handlePttStart = () => {
      setIsPttRecording(true);
      clearPttHandoffPending();
      handlePlaybackStart();
    };

    const handlePttStop = () => {
      setIsPttRecording(false);
      if (awaitingMicPermissionPromptRef.current) {
        void verifyAndRestoreWakeWord();
      }
      handlePlaybackStop();
    };

    const handleTranscribingStart = () => {
      setIsPttTranscribing(true);
    };

    const handleTranscribingStop = () => {
      setIsPttTranscribing(false);
    };

    window.addEventListener('aira-audio-playback-start', handlePlaybackStart);
    window.addEventListener('aira-audio-playback-stop', handlePlaybackStop);
    window.addEventListener('aira-ptt-recording-start', handlePttStart);
    window.addEventListener('aira-ptt-recording-stop', handlePttStop);
    window.addEventListener('aira-ptt-transcribing-start', handleTranscribingStart);
    window.addEventListener('aira-ptt-transcribing-stop', handleTranscribingStop);

    return () => {
      if (resumeTimeout) clearTimeout(resumeTimeout);
      window.removeEventListener('aira-audio-playback-start', handlePlaybackStart);
      window.removeEventListener('aira-audio-playback-stop', handlePlaybackStop);
      window.removeEventListener('aira-ptt-recording-start', handlePttStart);
      window.removeEventListener('aira-ptt-recording-stop', handlePttStop);
      window.removeEventListener('aira-ptt-transcribing-start', handleTranscribingStart);
      window.removeEventListener('aira-ptt-transcribing-stop', handleTranscribingStop);
    };
  }, [clearPttHandoffPending, verifyAndRestoreWakeWord]);

  const handleQuickAction = (promptText: string) => {
    setPrefilledInput(promptText);
  };

  const handleSaveWakeWordSettings = (newSettings: {
    enabled: boolean;
    sensitivity: 'low' | 'balanced' | 'high';
    chimeOnTrigger: boolean;
    isMuted: boolean;
  }) => {
    // Never persist transient TTS/PTT auto-mute state into localStorage
    const persistedIsMuted = wasAutoMutedForPlaybackRef.current
      ? userMutedPrefRef.current
      : Boolean(newSettings.isMuted);
    userMutedPrefRef.current = persistedIsMuted;

    if (!newSettings.enabled) {
      wasAutoMutedForPlaybackRef.current = false;
      setIsWakeWordRecovering(false);
    }

    const persistedSettings = {
      ...newSettings,
      isMuted: persistedIsMuted,
    };
    localStorage.setItem('aira_wakeword_settings', JSON.stringify(persistedSettings));

    const runtimeSettings = {
      ...persistedSettings,
      isMuted:
        newSettings.enabled && (persistedIsMuted || wasAutoMutedForPlaybackRef.current),
    };
    setWakeWordSettings(runtimeSettings);
    awaitingMicPermissionPromptRef.current = false;
    setErrorMessage((prev) =>
      prev && /Microphone permission|Microphone device/i.test(prev) ? null : prev
    );
  };

  const toggleWakeWordMute = () => {
    const nextMuted = !wakeWordSettingsRef.current.isMuted;
    userMutedPrefRef.current = nextMuted;
    wasAutoMutedForPlaybackRef.current = false;
    const next = { ...wakeWordSettingsRef.current, isMuted: nextMuted };
    localStorage.setItem('aira_wakeword_settings', JSON.stringify(next));
    setWakeWordSettings(next);
    if (backendOnlineRef.current === true) {
      api.toggleWakeWord({ is_muted: nextMuted }).catch(() => {});
    }
  };

  const activeConv = conversations.find((c) => c.id === activeConvId);

  return (
    <div className="app-container">
      {/* 1. LEFT SIDEBAR */}
      <Sidebar
        conversations={conversations}
        activeId={activeConvId}
        onSelect={setActiveConvId}
        onNewChat={handleNewChat}
        onDelete={handleDeleteConversation}
        onOpenSettings={() => setIsWakeWordModalOpen(true)}
        isCollapsed={isSidebarCollapsed}
        onToggleCollapse={() => setIsSidebarCollapsed((prev) => !prev)}
        isMobileOpen={isMobileSidebarOpen}
        onCloseMobile={() => setIsMobileSidebarOpen(false)}
      />

      {/* 2. CENTER WORKSPACE */}
      <main className="chat-main">
        {/* Header Bar */}
        <header className="chat-header">
          <div className="header-left">
            {/* Mobile Hamburger Trigger */}
            <button
              type="button"
              className="mobile-hamburger-btn"
              onClick={() => setIsMobileSidebarOpen(true)}
              aria-label="Open mobile navigation"
            >
              <Menu size={18} />
            </button>

            <span className="header-conversation-title">
              {activeConv ? activeConv.title : 'New Conversation'}
            </span>
          </div>

          <div className="header-right">
            {/* Wake-Word Listening Indicator / Quick Toggle */}
            {wakeWordSettings.enabled &&
            (wakeWordListener.isListening ||
              isWakeWordRecovering ||
              isPttRecording ||
              isPttTranscribing ||
              isWakeGreetingActive ||
              isHandsFreeSpeaking ||
              isPttHandoffPending ||
              isStreaming) ? (
              <button
                type="button"
                className={`wakeword-pill-btn ${wakeWordSettings.isMuted ? 'muted' : ''}`}
                onClick={toggleWakeWordMute}
                title={wakeWordSettings.isMuted ? 'Wake word muted. Click to unmute.' : '"Hey Aira" is listening. Click to mute.'}
              >
                <div className="wakeword-pulse-dot" />
                {wakeWordSettings.isMuted ? <MicOff size={13} /> : <Mic size={13} />}
                <span>{wakeWordSettings.isMuted ? 'Muted' : 'Hey Aira'}</span>
              </button>
            ) : (
              <button
                type="button"
                className="wakeword-pill-btn"
                style={{ opacity: 0.7 }}
                onClick={() => setIsWakeWordModalOpen(true)}
                title="Enable hands-free 'Hey Aira' wake word"
              >
                <MicOff size={13} />
                <span>Wake Word Off</span>
              </button>
            )}

            {/* Model Selector */}
            <ModelSelector
              models={availableModels}
              selectedModel={selectedModel}
              onSelectModel={setSelectedModel}
              isLoading={isModelsLoading}
              error={modelsError}
              disabled={isStreaming}
            />

            {/* Settings Trigger */}
            <button
              type="button"
              className="header-icon-btn"
              onClick={() => setIsWakeWordModalOpen(true)}
              title="Wake-Word & Assistant Settings"
            >
              <Settings size={16} />
            </button>

            {/* Backend Online Pill */}
            <div className={`status-pill ${backendOnline ? 'online' : ''}`}>
              <div className="status-dot" />
              <span>{backendOnline ? 'Online' : 'Offline'}</span>
            </div>
          </div>
        </header>

        {/* Global Error Banner */}
        {(errorMessage || audioPlayer.error) && (
          <div className="error-banner">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <AlertCircle size={16} />
              <span>{errorMessage || audioPlayer.error}</span>
            </div>
          </div>
        )}

        {/* Content Area: Hero Greeting (when no messages) OR Message History */}
        <div className="chat-content-viewport">
          {messages.length === 0 ? (
            <HeroGreeting onSelectPrompt={handleQuickAction} />
          ) : (
            <div className="messages-viewport">
              {messages.map((msg) => (
                <MessageBubble
                  key={msg.id}
                  message={msg}
                  isPlayingTTS={audioPlayer.isPlaying && audioPlayer.activeMessageId === msg.id}
                  isLoadingTTS={audioPlayer.isLoading && audioPlayer.activeMessageId === msg.id}
                  onPlayTTS={(messageId, text, lang) => audioPlayer.play(messageId, text, lang)}
                  onStopTTS={() => audioPlayer.stop()}
                />
              ))}
              <div ref={messagesEndRef} />
            </div>
          )}
        </div>

        {/* Bottom Chat Composer with Microphone, Input, Send, and Quick Action Pills */}
        <ChatInput
          onSendMessage={handleSendMessage}
          onAutoSubmitTranscript={handleAutoSubmitTranscript}
          onHandsFreeNoSpeech={handleHandsFreeSessionEnd}
          onHandsFreeCancel={handleHandsFreeSessionEnd}
          onHandsFreeError={handleHandsFreeSessionEnd}
          onStop={handleStop}
          isStreaming={isStreaming}
          disabled={!backendOnline}
          initialValue={prefilledInput}
          onSelectAction={handleQuickAction}
        />
      </main>

      {/* 3. RIGHT SIDEBAR */}
      <RightSidebar backendOnline={backendOnline} selectedModel={selectedModel} />

      {/* Wake-Word Privacy Onboarding / Settings Modal */}
      <WakeWordModal
        isOpen={isWakeWordModalOpen}
        settings={wakeWordSettings}
        onClose={() => setIsWakeWordModalOpen(false)}
        onSave={handleSaveWakeWordSettings}
      />
    </div>
  );
};
