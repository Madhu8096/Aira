import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import { ModelSelector } from '../components/ModelSelector';
import { api } from '../api/client';

describe('ModelSelector Component', () => {
  it('renders loading state when isLoading is true', () => {
    render(
      <ModelSelector
        models={[]}
        selectedModel={null}
        onSelectModel={vi.fn()}
        isLoading={true}
        error={null}
      />
    );
    expect(screen.getByTestId('model-selector-loading')).toBeInTheDocument();
    expect(screen.getByText('Discovering models...')).toBeInTheDocument();
  });

  it('renders error state when model discovery fails', () => {
    render(
      <ModelSelector
        models={[]}
        selectedModel={null}
        onSelectModel={vi.fn()}
        isLoading={false}
        error="Unable to connect to Ollama"
      />
    );
    expect(screen.getByTestId('model-selector-error')).toBeInTheDocument();
    expect(screen.getByText('Model discovery offline')).toBeInTheDocument();
  });

  it('renders empty state when no models are discovered', () => {
    render(
      <ModelSelector
        models={[]}
        selectedModel={null}
        onSelectModel={vi.fn()}
        isLoading={false}
        error={null}
      />
    );
    expect(screen.getByTestId('model-selector-empty')).toBeInTheDocument();
    expect(screen.getByText('No local models found')).toBeInTheDocument();
  });

  it('renders model list and handles selection change', () => {
    const onSelect = vi.fn();
    const models = ['qwen2.5:3b', 'llama3.2:1b'];

    render(
      <ModelSelector
        models={models}
        selectedModel="qwen2.5:3b"
        onSelectModel={onSelect}
        isLoading={false}
        error={null}
      />
    );

    const dropdown = screen.getByTestId('model-dropdown') as HTMLSelectElement;
    expect(dropdown).toBeInTheDocument();
    expect(dropdown.value).toBe('qwen2.5:3b');
    expect(screen.getByText('qwen2.5:3b')).toBeInTheDocument();
    expect(screen.getByText('llama3.2:1b')).toBeInTheDocument();

    fireEvent.change(dropdown, { target: { value: 'llama3.2:1b' } });
    expect(onSelect).toHaveBeenCalledWith('llama3.2:1b');
  });

  it('disables dropdown when disabled prop is true', () => {
    render(
      <ModelSelector
        models={['qwen2.5:3b']}
        selectedModel="qwen2.5:3b"
        onSelectModel={vi.fn()}
        isLoading={false}
        error={null}
        disabled={true}
      />
    );

    const dropdown = screen.getByTestId('model-dropdown') as HTMLSelectElement;
    expect(dropdown).toBeDisabled();
  });
});

describe('API Client Model Integration', () => {
  it('forwards selected model to start_chat_stream', async () => {
    // Mock global fetch for browser/web mode
    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: new Headers({ 'content-type': 'text/event-stream' }),
      body: new ReadableStream({
        start(controller) {
          controller.enqueue(new TextEncoder().encode('event: start\ndata: {"assistant_message_id":"a1"}\n\n'));
          controller.enqueue(new TextEncoder().encode('event: complete\ndata: {"content":"Done"}\n\n'));
          controller.close();
        },
      }),
    });
    global.fetch = mockFetch;

    const onStart = vi.fn();
    const onComplete = vi.fn();

    await api.streamChat(
      'conv_123',
      {
        content: 'Hello with custom model',
        client_message_id: 'client_001',
        model: 'qwen2.5:3b',
      },
      { onStart, onComplete }
    );

    expect(mockFetch).toHaveBeenCalledTimes(1);
    const [url, options] = mockFetch.mock.calls[0];
    expect(url).toContain('/api/v1/conversations/conv_123/messages');
    const sentBody = JSON.parse(options.body);
    expect(sentBody.content).toBe('Hello with custom model');
    expect(sentBody.client_message_id).toBe('client_001');
    expect(sentBody.model).toBe('qwen2.5:3b');
  });

  it('omits model or passes null when no model is specified', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: new Headers({ 'content-type': 'text/event-stream' }),
      body: new ReadableStream({
        start(controller) {
          controller.enqueue(new TextEncoder().encode('event: complete\ndata: {"content":"Done"}\n\n'));
          controller.close();
        },
      }),
    });
    global.fetch = mockFetch;

    await api.streamChat(
      'conv_123',
      {
        content: 'Hello default model',
        client_message_id: 'client_002',
      },
      {}
    );

    const [, options] = mockFetch.mock.calls[0];
    const sentBody = JSON.parse(options.body);
    expect(sentBody.content).toBe('Hello default model');
    expect(sentBody.model).toBeUndefined();
  });
});
