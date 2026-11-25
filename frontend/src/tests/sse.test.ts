import { describe, expect, it, vi } from "vitest";
import { parseSseChunk, streamChatTurn, type ChatStreamEvent } from "../api/sse";

describe("SSE Parser & Stream Client", () => {
  it("parses partial multi-chunk SSE frames cleanly", () => {
    const chunk1 = 'event: node_started\ndata: {"node":"classify_intent"}\n\nevent: tok';
    const res1 = parseSseChunk(chunk1);
    expect(res1.events).toHaveLength(1);
    expect(res1.events[0]).toEqual({
      event: "node_started",
      data: '{"node":"classify_intent"}',
    });

    const chunk2 = `${res1.remainder}en\ndata: {"text":"Hello "}\n\nevent: done\ndata: {"thread_id":"11111111-1111-4111-8111-111111111111","request_id":"req-1"}\n\n`;
    const res2 = parseSseChunk(chunk2);
    expect(res2.remainder).toBe("");
    expect(res2.events).toHaveLength(2);
    expect(res2.events[0]?.event).toBe("token");
    expect(res2.events[1]?.event).toBe("done");
  });

  it("streams validated events and handles mid-stream error payloads", async () => {
    const encoder = new TextEncoder();
    const parts = [
      'event: node_started\ndata: {"node":"classify_intent"}\n\n',
      'event: node_completed\ndata: {"node":"classify_intent","latency_ms":120.5}\n\n',
      'event: token\ndata: {"text":"iPhone 17 emits 55 kg CO2e [1]."}\n\n',
      'event: error\ndata: {"error":"An error occurred while generating the response.","request_id":"req-99"}\n\n',
    ];

    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const p of parts) {
          controller.enqueue(encoder.encode(p));
        }
        controller.close();
      },
    });

    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(stream, {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      })
    );

    const received: ChatStreamEvent[] = [];
    await streamChatTurn({
      message: "Tell me about iPhone 17",
      onEvent: (evt) => received.push(evt),
    });

    fetchMock.mockRestore();

    expect(received.map((e) => e.type)).toEqual([
      "node_started",
      "node_completed",
      "token",
      "error",
    ]);
    expect(received[3]).toEqual({
      type: "error",
      data: {
        error: "An error occurred while generating the response.",
        request_id: "req-99",
      },
    });
  });
});
