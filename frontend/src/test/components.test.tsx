import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import { Sidebar } from '../components/Sidebar';
import { MessageBubble } from '../components/MessageBubble';
import { ChatInput } from '../components/ChatInput';
import { Conversation, Message } from '../types';

describe('Frontend UI Components', () => {
  it('renders Sidebar with conversations and handles selection and creation', () => {
    const mockConversations: Conversation[] = [
      {
        id: 'c1',
        title: 'Session Alpha',
        is_pinned: false,
        is_archived: false,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      },
      {
        id: 'c2',
        title: 'Session Beta',
        is_pinned: true,
        is_archived: false,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      },
    ];

    const onSelect = vi.fn();
    const onNewChat = vi.fn();
    const onDelete = vi.fn();

    render(
      <Sidebar
        conversations={mockConversations}
        activeId="c1"
        onSelect={onSelect}
        onNewChat={onNewChat}
        onDelete={onDelete}
      />
    );

    expect(screen.getByText('Aira AI')).toBeInTheDocument();
    expect(screen.getByText('Session Alpha')).toBeInTheDocument();
    expect(screen.getByText('Session Beta')).toBeInTheDocument();

    // Click conversation
    fireEvent.click(screen.getByText('Session Beta'));
    expect(onSelect).toHaveBeenCalledWith('c2');

    // Click new chat
    fireEvent.click(screen.getByText('New Chat'));
    expect(onNewChat).toHaveBeenCalled();
  });

  it('renders MessageBubble correctly for user and assistant roles', () => {
    const userMsg: Message = {
      id: 'm1',
      conversation_id: 'c1',
      role: 'user',
      content: 'Hello Aira',
      status: 'completed',
      created_at: '2026-11-28T10:00:00Z',
      updated_at: '2026-11-28T10:00:00Z',
    };

    const asstMsg: Message = {
      id: 'm2',
      conversation_id: 'c1',
      role: 'assistant',
      content: 'I am typing a response',
      status: 'streaming',
      created_at: '2026-11-28T10:00:01Z',
      updated_at: '2026-11-28T10:00:01Z',
    };

    const { rerender } = render(<MessageBubble message={userMsg} />);
    expect(screen.getByText('Hello Aira')).toBeInTheDocument();

    rerender(<MessageBubble message={asstMsg} />);
    expect(screen.getByText('I am typing a response')).toBeInTheDocument();
    expect(screen.getByText('(typing...)')).toBeInTheDocument();
  });

  it('handles ChatInput send and stop actions', () => {
    const onSendMessage = vi.fn();
    const onStop = vi.fn();

    const { rerender } = render(
      <ChatInput
        onSendMessage={onSendMessage}
        onStop={onStop}
        isStreaming={false}
        disabled={false}
      />
    );

    const input = screen.getByPlaceholderText('Ask Aira anything...');
    fireEvent.change(input, { target: { value: 'Can you summarize this code?' } });
    fireEvent.keyDown(input, { key: 'Enter', shiftKey: false });

    expect(onSendMessage).toHaveBeenCalledWith('Can you summarize this code?');

    // Rerender in streaming state -> stop button must appear
    rerender(
      <ChatInput
        onSendMessage={onSendMessage}
        onStop={onStop}
        isStreaming={true}
        disabled={false}
      />
    );

    const stopBtn = screen.getByTitle('Stop generation');
    fireEvent.click(stopBtn);
    expect(onStop).toHaveBeenCalled();
  });
});
