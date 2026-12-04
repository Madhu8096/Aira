import {
  Conversation,
  ConversationCreate,
  ConversationUpdate,
  Message,
  ChatRequest,
  ModelsResponse,
  STTRequest,
  STTResponse,
  TTSRequest,
  TTSResponse,
  WakeWordConfigPayload,
  WakeWordDetectResponse,
  WakeWordStatusResponse,
} from '../types';
import { parseSSEStream, SSECallbacks } from './sse';

const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';

// Check if running inside Tauri desktop environment
const isTauri = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = 'ApiError';
  }
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const errorBody = await res.text().catch(() => '');
    throw new ApiError(res.status, errorBody || res.statusText);
  }
  return res.json() as Promise<T>;
}

function parseTauriInvokeError(err: unknown): ApiError {
  if (err instanceof ApiError) {
    return err;
  }
  const raw = err instanceof Error ? err.message : typeof err === 'string' ? err : String(err || '');
  const httpMatch = raw.match(/^HTTP\s+(\d{3})(?::\s*([\s\S]*))?$/);
  if (httpMatch) {
    const status = parseInt(httpMatch[1], 10);
    const bodyText = (httpMatch[2] || '').trim();
    if (bodyText) {
      try {
        const parsed = JSON.parse(bodyText);
        const detail = parsed?.detail ?? parsed?.error ?? parsed?.message;
        if (typeof detail === 'string' && detail.trim()) {
          return new ApiError(status, detail.trim());
        }
      } catch {
        // Non-JSON error body; keep raw detail text
      }
      return new ApiError(status, bodyText);
    }
    return new ApiError(status, `HTTP ${status} error`);
  }
  return new ApiError(0, raw.trim() || 'Local backend IPC request failed.');
}

async function tauriRequest<T>(method: string, path: string, body?: any): Promise<T> {
  const { invoke } = await import('@tauri-apps/api/core');
  let responseStr: string;
  try {
    responseStr = await invoke<string>('send_http_request', {
      method,
      path,
      body: body ? JSON.stringify(body) : null,
    });
  } catch (err) {
    throw parseTauriInvokeError(err);
  }

  try {
    return JSON.parse(responseStr) as T;
  } catch {
    return responseStr as unknown as T;
  }
}

export const api = {
  // Health
  async checkHealth(): Promise<{ application: string; status: string; version: string }> {
    if (isTauri) {
      const { invoke } = await import('@tauri-apps/api/core');
      const isRunning = await invoke<boolean>('check_backend_status');
      if (!isRunning) {
        throw new ApiError(503, 'Local backend sidecar is not ready yet');
      }
      const data = await tauriRequest<{ application: string; status: string; version: string }>('GET', '/health');
      if (!data || data.status !== 'healthy') {
        throw new ApiError(503, 'Local backend health check returned unhealthy status');
      }
      return data;
    }
    const res = await fetch(`${API_BASE}/health`);
    return handleResponse(res);
  },

  // Model Discovery
  async getModels(): Promise<ModelsResponse> {
    if (isTauri) {
      return tauriRequest<ModelsResponse>('GET', '/api/v1/models');
    }
    const res = await fetch(`${API_BASE}/api/v1/models`);
    return handleResponse(res);
  },

  // Conversations
  async listConversations(limit = 50, offset = 0): Promise<Conversation[]> {
    if (isTauri) {
      return tauriRequest<Conversation[]>('GET', `/api/v1/conversations?limit=${limit}&offset=${offset}`);
    }
    const res = await fetch(`${API_BASE}/api/v1/conversations?limit=${limit}&offset=${offset}`);
    return handleResponse(res);
  },

  async createConversation(payload: ConversationCreate): Promise<Conversation> {
    if (isTauri) {
      return tauriRequest<Conversation>('POST', '/api/v1/conversations', payload);
    }
    const res = await fetch(`${API_BASE}/api/v1/conversations`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async getConversation(id: string): Promise<Conversation> {
    if (isTauri) {
      return tauriRequest<Conversation>('GET', `/api/v1/conversations/${id}`);
    }
    const res = await fetch(`${API_BASE}/api/v1/conversations/${id}`);
    return handleResponse(res);
  },

  async updateConversation(id: string, payload: ConversationUpdate): Promise<Conversation> {
    if (isTauri) {
      return tauriRequest<Conversation>('PATCH', `/api/v1/conversations/${id}`, payload);
    }
    const res = await fetch(`${API_BASE}/api/v1/conversations/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async deleteConversation(id: string): Promise<void> {
    if (isTauri) {
      await tauriRequest<void>('DELETE', `/api/v1/conversations/${id}`);
      return;
    }
    const res = await fetch(`${API_BASE}/api/v1/conversations/${id}`, {
      method: 'DELETE',
    });
    if (!res.ok) {
      throw new ApiError(res.status, 'Failed to delete conversation');
    }
  },

  // Messages
  async listMessages(conversationId: string, limit = 100): Promise<Message[]> {
    if (isTauri) {
      return tauriRequest<Message[]>('GET', `/api/v1/conversations/${conversationId}/messages?limit=${limit}`);
    }
    const res = await fetch(
      `${API_BASE}/api/v1/conversations/${conversationId}/messages?limit=${limit}`
    );
    return handleResponse(res);
  },

  // SSE Chat stream
  async streamChat(
    conversationId: string,
    payload: ChatRequest,
    callbacks: SSECallbacks,
    signal?: AbortSignal
  ): Promise<void> {
    if (isTauri) {
      const { invoke } = await import('@tauri-apps/api/core');
      const { listen } = await import('@tauri-apps/api/event');

      const unlisten = await listen<{ event: string; data: string }>('chat_token', (event) => {
        const { event: eventType, data } = event.payload;
        try {
          const parsed = JSON.parse(data);
          if (eventType === 'start' && callbacks.onStart) {
            callbacks.onStart(parsed);
          } else if (eventType === 'delta' && callbacks.onDelta) {
            callbacks.onDelta(parsed);
          } else if (eventType === 'complete' && callbacks.onComplete) {
            callbacks.onComplete(parsed);
            unlisten();
          } else if (eventType === 'error' && callbacks.onError) {
            callbacks.onError(parsed);
            unlisten();
          }
        } catch {
          // Pass raw text if not json
        }
      });

      if (signal) {
        signal.addEventListener('abort', () => {
          invoke('cancel_chat_stream');
          unlisten();
        });
      }

      await invoke('start_chat_stream', {
        conversationId,
        content: payload.content,
        clientMessageId: payload.client_message_id,
        model: payload.model ?? null,
      });
      return;
    }

    const res = await fetch(`${API_BASE}/api/v1/conversations/${conversationId}/messages`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
      },
      body: JSON.stringify(payload),
      signal,
    });

    if (!res.ok) {
      const errText = await res.text().catch(() => '');
      throw new ApiError(res.status, errText || 'Failed to start chat stream');
    }

    await parseSSEStream(res, callbacks, signal);
  },

  // Voice Speech-to-Text
  async transcribeAudio(payload: STTRequest): Promise<STTResponse> {
    if (isTauri) {
      return tauriRequest<STTResponse>('POST', '/api/v1/voice/transcribe', payload);
    }
    const res = await fetch(`${API_BASE}/api/v1/voice/transcribe`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  // Voice Text-to-Speech
  async synthesizeSpeech(payload: TTSRequest): Promise<TTSResponse> {
    if (isTauri) {
      return tauriRequest<TTSResponse>('POST', '/api/v1/voice/synthesize', payload);
    }
    const res = await fetch(`${API_BASE}/api/v1/voice/synthesize`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  // Wake-Word APIs
  async getWakeWordStatus(): Promise<WakeWordStatusResponse> {
    if (isTauri) {
      return tauriRequest<WakeWordStatusResponse>('GET', '/api/v1/voice/wake-word/status');
    }
    const res = await fetch(`${API_BASE}/api/v1/voice/wake-word/status`);
    return handleResponse(res);
  },

  async updateWakeWordConfig(payload: WakeWordConfigPayload): Promise<WakeWordStatusResponse> {
    if (isTauri) {
      return tauriRequest<WakeWordStatusResponse>('POST', '/api/v1/voice/wake-word/config', payload);
    }
    const res = await fetch(`${API_BASE}/api/v1/voice/wake-word/config`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async detectWakeWord(audioBase64: string): Promise<WakeWordDetectResponse> {
    if (isTauri) {
      return tauriRequest<WakeWordDetectResponse>('POST', '/api/v1/voice/wake-word/detect', {
        audio_base64: audioBase64,
      });
    }
    const res = await fetch(`${API_BASE}/api/v1/voice/wake-word/detect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ audio_base64: audioBase64 }),
    });
    return handleResponse(res);
  },

  async toggleWakeWord(payload: { enabled?: boolean; is_muted?: boolean }): Promise<WakeWordStatusResponse> {
    if (isTauri) {
      return tauriRequest<WakeWordStatusResponse>('POST', '/api/v1/voice/wake-word/toggle', payload);
    }
    const res = await fetch(`${API_BASE}/api/v1/voice/wake-word/toggle`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },
};
