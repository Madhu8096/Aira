import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const invokeMock = vi.fn();

vi.mock('@tauri-apps/api/core', () => ({
  invoke: (...args: any[]) => invokeMock(...args),
}));

describe('API Client Tauri Health Check', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
    (window as any).__TAURI_INTERNALS__ = {};
    globalThis.fetch = vi.fn();
  });

  afterEach(() => {
    delete (window as any).__TAURI_INTERNALS__;
    globalThis.fetch = originalFetch;
  });

  it('does not fall back to port 8000 fetch in Tauri mode when sidecar is not ready yet', async () => {
    invokeMock.mockResolvedValueOnce(false);
    const { api } = await import('../api/client');

    await expect(api.checkHealth()).rejects.toThrow('Local backend sidecar is not ready yet');
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it('returns healthy status via Tauri IPC when sidecar is running', async () => {
    invokeMock
      .mockResolvedValueOnce(true)
      .mockResolvedValueOnce(
        JSON.stringify({ application: 'Aira AI', status: 'healthy', version: '0.1.0' })
      );
    const { api } = await import('../api/client');

    const res = await api.checkHealth();
    expect(res).toEqual({ application: 'Aira AI', status: 'healthy', version: '0.1.0' });
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it('converts Tauri HTTP error strings into ApiError instances with exact detail instead of masking them', async () => {
    invokeMock.mockRejectedValueOnce(
      'HTTP 429: {"detail":"Inference engine is busy with \'llm\'. Request timed out."}'
    );
    const { api, ApiError } = await import('../api/client');

    let caught: unknown;
    try {
      await api.transcribeAudio({ audio_base64: 'dGVzdA==', language: 'en' });
    } catch (err) {
      caught = err;
    }

    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as InstanceType<typeof ApiError>).status).toBe(429);
    expect((caught as Error).message).toContain("Inference engine is busy with 'llm'");
  });

  it('converts non-HTTP Tauri transport string rejections into Error/ApiError messages', async () => {
    invokeMock.mockRejectedValueOnce('Connection error: target refused');
    const { api, ApiError } = await import('../api/client');

    await expect(
      api.transcribeAudio({ audio_base64: 'dGVzdA==', language: 'en' })
    ).rejects.toMatchObject({
      status: 0,
      message: 'Connection error: target refused',
    });
    expect(ApiError).toBeDefined();
  });
});
