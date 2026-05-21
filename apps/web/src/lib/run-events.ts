import type { AnalysisEvent } from "@/lib/api";

export const WS_BASE_URL = stripTrailingSlash(
  process.env.NEXT_PUBLIC_WS_BASE_URL ??
    deriveWebSocketBase(process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8010")
);

export type RunEventHandlers = {
  onEvent?: (event: AnalysisEvent) => void;
  onError?: (error: Event | Error) => void;
  onClose?: () => void;
};

export function openRunEventSocket(runId: string, handlers: RunEventHandlers = {}) {
  const socket = new WebSocket(`${WS_BASE_URL}/ws/runs/${encodeURIComponent(runId)}`);

  socket.onmessage = (message) => {
    try {
      handlers.onEvent?.(JSON.parse(message.data as string) as AnalysisEvent);
    } catch (error) {
      handlers.onError?.(error instanceof Error ? error : new Error("Unable to parse run event."));
    }
  };
  socket.onerror = (event) => handlers.onError?.(event);
  socket.onclose = () => handlers.onClose?.();

  return socket;
}

export function deriveWebSocketBase(apiBaseUrl: string) {
  if (apiBaseUrl.startsWith("https://")) return apiBaseUrl.replace(/^https:\/\//, "wss://");
  if (apiBaseUrl.startsWith("http://")) return apiBaseUrl.replace(/^http:\/\//, "ws://");
  return apiBaseUrl;
}

function stripTrailingSlash(value: string) {
  return value.endsWith("/") ? value.slice(0, -1) : value;
}
