import {
  ChartSpecSchema,
  CitationsEventDataSchema,
  ContextUsageSchema,
  DoneEventDataSchema,
  ErrorEventDataSchema,
  NodeCompletedDataSchema,
  NodeStartedDataSchema,
  StateDiffDataSchema,
  TokenDataSchema,
  ToolCalledDataSchema,
  ToolResultDataSchema,
  type ChartSpec,
  type CitationItem,
  type ContextUsage,
} from "../types/schemas";
import { ApiError, getAccessToken, refreshSession } from "./client";

export interface RawSseFrame {
  event: string;
  data: string;
}

export function parseSseChunk(buffer: string): {
  events: RawSseFrame[];
  remainder: string;
} {
  const normalized = buffer.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  const remainder = blocks.pop() ?? "";
  const events: RawSseFrame[] = [];

  for (const block of blocks) {
    if (!block.trim()) {
      continue;
    }
    let eventName = "message";
    const dataLines: string[] = [];

    for (const line of block.split("\n")) {
      if (line.startsWith(":")) {
        continue;
      }
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (dataLines.length > 0) {
      events.push({ event: eventName, data: dataLines.join("\n") });
    }
  }

  return { events, remainder };
}

export type ChatStreamEvent =
  | { type: "node_started"; data: { node: string } }
  | { type: "node_completed"; data: { node: string; latency_ms: number } }
  | { type: "state_diff"; data: { node: string; diff: Record<string, unknown> } }
  | { type: "token"; data: { text: string } }
  | { type: "tool_called"; data: { tool: string; hint?: string } }
  | { type: "tool_result"; data: { tool: string; status: "ok" | "blocked" | "error"; summary: string } }
  | { type: "citations"; data: { citations: CitationItem[] } }
  | { type: "chart_spec"; data: ChartSpec }
  | { type: "context_usage"; data: ContextUsage }
  | { type: "done"; data: { thread_id: string; request_id: string } }
  | { type: "error"; data: { error: string; request_id?: string } };

function decodeSseFrame(frame: RawSseFrame): ChatStreamEvent | null {
  let jsonPayload: unknown;
  try {
    jsonPayload = JSON.parse(frame.data);
  } catch {
    return null;
  }

  switch (frame.event) {
    case "node_started": {
      const parsed = NodeStartedDataSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "node_started", data: parsed.data } : null;
    }
    case "node_completed": {
      const parsed = NodeCompletedDataSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "node_completed", data: parsed.data } : null;
    }
    case "state_diff": {
      const parsed = StateDiffDataSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "state_diff", data: parsed.data } : null;
    }
    case "token": {
      const parsed = TokenDataSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "token", data: parsed.data } : null;
    }
    case "tool_called": {
      const parsed = ToolCalledDataSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "tool_called", data: parsed.data } : null;
    }
    case "tool_result": {
      const parsed = ToolResultDataSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "tool_result", data: parsed.data } : null;
    }
    case "citations": {
      const parsed = CitationsEventDataSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "citations", data: parsed.data } : null;
    }
    case "chart_spec": {
      const parsed = ChartSpecSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "chart_spec", data: parsed.data } : null;
    }
    case "context_usage": {
      const parsed = ContextUsageSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "context_usage", data: parsed.data } : null;
    }
    case "done": {
      const parsed = DoneEventDataSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "done", data: parsed.data } : null;
    }
    case "error": {
      const parsed = ErrorEventDataSchema.safeParse(jsonPayload);
      return parsed.success ? { type: "error", data: parsed.data } : null;
    }
    default:
      return null;
  }
}

export async function streamChatTurn(params: {
  message: string;
  threadId?: string | null;
  signal?: AbortSignal;
  onEvent: (event: ChatStreamEvent) => void;
}): Promise<void> {
  const executeFetch = async (): Promise<Response> => {
    const headers = new Headers({
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    });
    const token = getAccessToken();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    return fetch("/api/v1/chat/stream", {
      method: "POST",
      credentials: "include",
      headers,
      body: JSON.stringify({
        message: params.message,
        thread_id: params.threadId ?? undefined,
      }),
      signal: params.signal,
    });
  };

  let response = await executeFetch();
  if (response.status === 401) {
    const refreshed = await refreshSession();
    if (refreshed) {
      response = await executeFetch();
    }
  }

  if (!response.ok) {
    let msg = `Chat stream failed (${response.status})`;
    let requestId: string | undefined;
    try {
      const errBody = (await response.json()) as {
        detail?: string;
        title?: string;
        request_id?: string;
      };
      msg = errBody.detail || errBody.title || msg;
      requestId = errBody.request_id;
    } catch {
      // ignore non-JSON errors
    }
    throw new ApiError(response.status, msg, requestId);
  }

  if (!response.body) {
    throw new Error("Streaming response body is missing");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const { events, remainder } = parseSseChunk(buffer);
      buffer = remainder;

      for (const frame of events) {
        const decoded = decodeSseFrame(frame);
        if (decoded) {
          params.onEvent(decoded);
        }
      }
    }

    if (buffer.trim()) {
      const { events } = parseSseChunk(`${buffer}\n\n`);
      for (const frame of events) {
        const decoded = decodeSseFrame(frame);
        if (decoded) {
          params.onEvent(decoded);
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}
