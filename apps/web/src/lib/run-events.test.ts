import { describe, expect, it } from "vitest";

import { deriveWebSocketBase } from "@/lib/run-events";

describe("deriveWebSocketBase", () => {
  it("converts HTTP API origins to WebSocket origins", () => {
    expect(deriveWebSocketBase("http://localhost:8000")).toBe("ws://localhost:8000");
    expect(deriveWebSocketBase("https://harnessgraph.example")).toBe("wss://harnessgraph.example");
  });
});
