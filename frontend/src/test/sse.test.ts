import { describe, it, expect, vi } from 'vitest';
import { parseSSEStream } from '../api/sse';

function createMockResponse(chunks: string[]): Response {
  let index = 0;
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    pull(controller) {
      if (index < chunks.length) {
        controller.enqueue(encoder.encode(chunks[index]));
        index++;
      } else {
        controller.close();
      }
    },
  });
  return new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } });
}

describe('SSE Stream Parser', () => {
  it('correctly parses start, delta, and complete events', async () => {
    const rawChunks = [
      'event: start\ndata: {"assistant_message_id": "asst_1", "status": "streaming"}\n\n',
      'event: delta\ndata: {"delta": "Hello", "assistant_message_id": "asst_1"}\n\n',
      'event: delta\ndata: {"delta": " world!", "assistant_message_id": "asst_1"}\n\n',
      'event: complete\ndata: {"assistant_message_id": "asst_1", "content": "Hello world!"}\n\n',
    ];

    const callbacks = {
      onStart: vi.fn(),
      onDelta: vi.fn(),
      onComplete: vi.fn(),
      onError: vi.fn(),
    };

    const res = createMockResponse(rawChunks);
    await parseSSEStream(res, callbacks);

    expect(callbacks.onStart).toHaveBeenCalledWith({
      assistant_message_id: 'asst_1',
      status: 'streaming',
    });
    expect(callbacks.onDelta).toHaveBeenCalledTimes(2);
    expect(callbacks.onDelta).toHaveBeenNthCalledWith(1, {
      delta: 'Hello',
      assistant_message_id: 'asst_1',
    });
    expect(callbacks.onDelta).toHaveBeenNthCalledWith(2, {
      delta: ' world!',
      assistant_message_id: 'asst_1',
    });
    expect(callbacks.onComplete).toHaveBeenCalledWith({
      assistant_message_id: 'asst_1',
      content: 'Hello world!',
    });
    expect(callbacks.onError).not.toHaveBeenCalled();
  });

  it('handles fragmented network chunks that split events across reads', async () => {
    // A single event split across 2 chunks
    const fragmentedChunks = [
      'event: delta\ndata: {"delta": "Frag',
      'mented chunk", "assistant_message_id": "asst_2"}\n\n',
    ];

    const callbacks = {
      onDelta: vi.fn(),
    };

    const res = createMockResponse(fragmentedChunks);
    await parseSSEStream(res, callbacks);

    expect(callbacks.onDelta).toHaveBeenCalledTimes(1);
    expect(callbacks.onDelta).toHaveBeenCalledWith({
      delta: 'Fragmented chunk',
      assistant_message_id: 'asst_2',
    });
  });

  it('handles multiple events packed into a single network read', async () => {
    const combinedChunk = [
      'event: delta\ndata: {"delta": "A"}\n\nevent: delta\ndata: {"delta": "B"}\n\n',
    ];

    const callbacks = {
      onDelta: vi.fn(),
    };

    const res = createMockResponse(combinedChunk);
    await parseSSEStream(res, callbacks);

    expect(callbacks.onDelta).toHaveBeenCalledTimes(2);
  });

  it('correctly invokes onError event callback', async () => {
    const errorChunks = [
      'event: error\ndata: {"assistant_message_id": "asst_err", "error": "Provider offline"}\n\n',
    ];

    const callbacks = {
      onError: vi.fn(),
    };

    const res = createMockResponse(errorChunks);
    await parseSSEStream(res, callbacks);

    expect(callbacks.onError).toHaveBeenCalledWith({
      assistant_message_id: 'asst_err',
      error: 'Provider offline',
    });
  });
});
