export interface Conversation {
  id: string;
  title: string;
  profile_id?: string | null;
  is_pinned: boolean;
  is_archived: boolean;
  last_message_at?: string | null;
  created_at: string;
  updated_at: string;
  deleted_at?: string | null;
}

export interface ConversationCreate {
  title?: string;
  profile_id?: string | null;
}

export interface ConversationUpdate {
  title?: string;
  is_pinned?: boolean;
  is_archived?: boolean;
}

export type MessageRole = 'user' | 'assistant' | 'system' | 'tool';
export type MessageStatus = 'pending' | 'streaming' | 'completed' | 'failed' | 'cancelled';

export interface Message {
  id: string;
  conversation_id: string;
  parent_id?: string | null;
  client_message_id?: string | null;
  role: MessageRole;
  content: string;
  status: MessageStatus;
  model?: string | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  latency_ms?: number | null;
  finish_reason?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ModelsResponse {
  models: string[];
  current_default: string;
}

export interface ChatRequest {
  content: string;
  client_message_id: string;
  model?: string | null;
  temperature?: number;
}

export interface SSEStartPayload {
  assistant_message_id: string;
  conversation_id: string;
  status: string;
}

export interface SSEDeltaPayload {
  delta: string;
  assistant_message_id: string;
}

export interface SSECompletePayload {
  assistant_message_id: string;
  content: string;
  status: string;
  finish_reason: string;
  duration_ms: number;
}

export interface SSEErrorPayload {
  assistant_message_id: string;
  error: string;
  status: string;
}

export type SupportedLanguage = 'auto' | 'en' | 'hi' | 'te';

export interface STTRequest {
  audio_base64: string;
  language?: SupportedLanguage;
}

export interface STTResponse {
  text: string;
  language: string;
  duration_seconds: number;
  processing_time_ms: number;
  model_name: string;
  confidence?: number | null;
}

export interface TTSRequest {
  text: string;
  language?: SupportedLanguage;
}

export interface TTSResponse {
  audio_base64: string;
  mime_type: string;
  duration_seconds: number;
  processing_time_ms: number;
  sample_rate?: number;
  language: string;
  voice_name: string;
  engine?: string;
}

export interface WakeWordStatusResponse {
  state: string;
  engine: string;
  engine_type: 'REAL_MODEL' | 'MOCK_TEST' | 'DISABLED' | 'INITIALIZATION_FAILED' | string;
  is_ready: boolean;
  model_sha256?: string | null;
  sensitivity: 'low' | 'balanced' | 'high';
  threshold: number;
  is_muted: boolean;
  chime_enabled: boolean;
  buffer_seconds: number;
  buffer_bytes: number;
}

export interface WakeWordConfigPayload {
  enabled: boolean;
  sensitivity?: 'low' | 'balanced' | 'high';
  is_muted?: boolean;
  chime_enabled?: boolean;
}

export interface WakeWordDetectResponse {
  detected: boolean;
  score: number;
  threshold: number;
  state: string;
  buffer_seconds: number;
}
