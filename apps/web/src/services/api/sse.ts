import {
  API_BASE,
  ApiError,
  apiErrorFromResponse,
  markdownChatUrl,
  ragStreamUrl,
} from './client';
import type { ChatQuestionInput, CitationInfo } from './types';

export type SseEventConsumer = (event: string, data: unknown) => void;

/**
 * Parse a `text/event-stream` response body into events. Handles multi-line
 * data, `event:` names, `: comments`, CRLF and a final frame without a blank line.
 */
export async function consumeSse(response: Response, onEvent: SseEventConsumer): Promise<void> {
  if (!response.body) {
    throw new ApiError(0, 'Streaming is not supported in this browser.');
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  let eventName = 'message';
  let dataLines: string[] = [];

  const dispatch = () => {
    if (dataLines.length === 0) {
      eventName = 'message';
      return;
    }
    const raw = dataLines.join('\n');
    dataLines = [];
    const name = eventName;
    eventName = 'message';
    let data: unknown = raw;
    try {
      data = JSON.parse(raw);
    } catch {
      // Keep the raw string when a frame is not JSON.
    }
    onEvent(name, data);
  };

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let newlineIndex = buffer.indexOf('\n');
      while (newlineIndex >= 0) {
        let line = buffer.slice(0, newlineIndex);
        buffer = buffer.slice(newlineIndex + 1);
        if (line.endsWith('\r')) line = line.slice(0, -1);
        if (line === '') {
          dispatch();
        } else if (line.startsWith(':')) {
          // SSE comment / heartbeat.
        } else if (line.startsWith('event:')) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith('data:')) {
          dataLines.push(line.slice(5).trimStart());
        }
        newlineIndex = buffer.indexOf('\n');
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) {
      const line = buffer.replace(/\r$/, '');
      if (line.startsWith('event:')) eventName = line.slice(6).trim();
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart());
    }
    dispatch();
  } finally {
    try {
      reader.releaseLock();
    } catch {
      // Ignore release errors after an aborted stream.
    }
  }
}

function isAbortError(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    (error as { name?: string }).name === 'AbortError'
  );
}

function networkError(): ApiError {
  return new ApiError(0, 'Unable to reach the backend service.');
}

export interface MarkdownStreamHandlers {
  onStart?: (model: { provider: string; name: string }) => void;
  onToken: (delta: string) => void;
  onFinish: (reason: 'complete' | 'stopped') => void;
  onError: (error: unknown) => void;
}

/** Thin non-RAG SSE stream for classic Markdown mode (backend resolves the chat provider). */
export async function streamMarkdownAnswer(
  messages: Array<{ role: string; content: string }>,
  handlers: MarkdownStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  let finished = false;
  let streamErrored = false;
  try {
    const response = await fetch(markdownChatUrl(), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify({
        messages: messages.map((message) => ({
          role: message.role,
          content: message.content,
        })),
      }),
      signal,
    });
    if (!response.ok) {
      handlers.onError(await apiErrorFromResponse(response));
      return;
    }
    await consumeSse(response, (event, data) => {
      const payload = (data ?? {}) as Record<string, unknown>;
      if (event === 'start') {
        const model = payload.model as { provider?: string; name?: string } | undefined;
        if (model?.provider && model?.name) {
          handlers.onStart?.({ provider: model.provider, name: model.name });
        }
      } else if (event === 'token') {
        if (typeof payload.delta === 'string' && payload.delta) handlers.onToken(payload.delta);
      } else if (event === 'done') {
        finished = true;
      } else if (event === 'error') {
        streamErrored = true;
        finished = true;
        const message =
          typeof payload.message === 'string' ? payload.message : 'The model request failed.';
        handlers.onError(new ApiError(502, message));
      }
    });
    if (!finished && !streamErrored) {
      handlers.onError(new ApiError(502, 'The stream ended unexpectedly.'));
    } else if (finished && !streamErrored) {
      handlers.onFinish('complete');
    }
  } catch (error) {
    if (isAbortError(error)) {
      handlers.onFinish('stopped');
      return;
    }
    handlers.onError(error instanceof ApiError ? error : networkError());
  }
}

export interface RagStreamHandlers {
  onStart?: (info: {
    session_id: string;
    message_id: string;
    user_message_id: string;
    model: { provider: string; name: string };
  }) => void;
  onCitation?: (citation: CitationInfo) => void;
  onToken: (delta: string) => void;
  onEnd: (info: {
    message_id: string;
    answer: string;
    citations: CitationInfo[];
    limitations: string[];
    model: { provider: string; name: string };
    incomplete: boolean;
  }) => void;
  onError: (error: unknown) => void;
  onAbort?: () => void;
}

/** Document-grounded RAG SSE stream for the PDF workspace chat panel. */
export async function streamRagAnswer(
  sessionId: string,
  input: ChatQuestionInput,
  handlers: RagStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  let finished = false;
  let streamErrored = false;
  try {
    const response = await fetch(ragStreamUrl(sessionId), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify(input),
      signal,
    });
    if (!response.ok) {
      handlers.onError(await apiErrorFromResponse(response));
      return;
    }
    await consumeSse(response, (event, data) => {
      const payload = (data ?? {}) as Record<string, unknown>;
      if (event === 'message_start') {
        handlers.onStart?.({
          session_id: String(payload.session_id ?? sessionId),
          message_id: String(payload.message_id ?? ''),
          user_message_id: String(payload.user_message_id ?? ''),
          model: (payload.model as { provider: string; name: string }) ?? {
            provider: '',
            name: '',
          },
        });
      } else if (event === 'citation') {
        handlers.onCitation?.(payload as unknown as CitationInfo);
      } else if (event === 'token') {
        if (typeof payload.delta === 'string' && payload.delta) handlers.onToken(payload.delta);
      } else if (event === 'message_end') {
        finished = true;
        handlers.onEnd({
          message_id: String(payload.message_id ?? ''),
          answer: String(payload.answer ?? ''),
          citations: Array.isArray(payload.citations)
            ? (payload.citations as CitationInfo[])
            : [],
          limitations: Array.isArray(payload.limitations)
            ? payload.limitations.map(String)
            : [],
          model: (payload.model as { provider: string; name: string }) ?? {
            provider: '',
            name: '',
          },
          incomplete: Boolean(payload.incomplete),
        });
      } else if (event === 'error') {
        streamErrored = true;
        finished = true;
        const message =
          typeof payload.message === 'string' ? payload.message : 'The model request failed.';
        handlers.onError(new ApiError(502, message));
      }
    });
    if (!finished && !streamErrored) {
      handlers.onError(new ApiError(502, 'The stream ended unexpectedly.'));
    }
  } catch (error) {
    if (isAbortError(error)) {
      handlers.onAbort?.();
      return;
    }
    handlers.onError(error instanceof ApiError ? error : networkError());
  }
}

export { API_BASE };
