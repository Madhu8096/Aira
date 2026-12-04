import {
  SSEStartPayload,
  SSEDeltaPayload,
  SSECompletePayload,
  SSEErrorPayload,
} from '../types';

export interface SSECallbacks {
  onStart?: (data: SSEStartPayload) => void;
  onDelta?: (data: SSEDeltaPayload) => void;
  onComplete?: (data: SSECompletePayload) => void;
  onError?: (data: SSEErrorPayload) => void;
}

/**
 * Robust SSE Stream Parser handling network fragmentation and multiple frames per chunk.
 */
export async function parseSSEStream(
  response: Response,
  callbacks: SSECallbacks,
  signal?: AbortSignal
): Promise<void> {
  const body = response.body;
  if (!body) {
    throw new Error('ReadableStream not supported by response');
  }

  const reader = body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  try {
    while (true) {
      if (signal?.aborted) {
        await reader.cancel();
        break;
      }

      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      // SSE frames end with two newlines
      const frames = buffer.split('\n\n');
      // Keep remaining incomplete frame in buffer
      buffer = frames.pop() ?? '';

      for (const frame of frames) {
        if (!frame.trim()) continue;

        let eventType = 'message';
        let dataStr = '';

        const lines = frame.split('\n');
        for (const line of lines) {
          if (line.startsWith('event:')) {
            eventType = line.slice(6).trim();
          } else if (line.startsWith('data:')) {
            dataStr = line.slice(5).trim();
          }
        }

        if (!dataStr) continue;

        try {
          const parsedData = JSON.parse(dataStr);
          switch (eventType) {
            case 'start':
              callbacks.onStart?.(parsedData as SSEStartPayload);
              break;
            case 'delta':
              callbacks.onDelta?.(parsedData as SSEDeltaPayload);
              break;
            case 'complete':
              callbacks.onComplete?.(parsedData as SSECompletePayload);
              break;
            case 'error':
              callbacks.onError?.(parsedData as SSEErrorPayload);
              break;
            default:
              break;
          }
        } catch (e) {
          console.warn('Failed to parse SSE JSON payload:', dataStr, e);
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}
