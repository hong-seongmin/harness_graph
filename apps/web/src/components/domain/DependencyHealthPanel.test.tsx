import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DependencyHealthPanel } from "@/components/domain/DependencyHealthPanel";

const apiMocks = vi.hoisted(() => ({
  getHealth: vi.fn(),
  getDependencyHealth: vi.fn()
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    apiClient: {
      ...actual.apiClient,
      getHealth: apiMocks.getHealth,
      getDependencyHealth: apiMocks.getDependencyHealth
    }
  };
});

describe("DependencyHealthPanel", () => {
  beforeEach(() => {
    apiMocks.getHealth.mockReset();
    apiMocks.getDependencyHealth.mockReset();
    apiMocks.getHealth.mockResolvedValue({
      status: "ok",
      service: "harnessgraph-api",
      environment: "local"
    });
    apiMocks.getDependencyHealth.mockResolvedValue({
      status: "warning",
      dependencies: {
        postgres: { status: "ok", detail: "reachable" },
        qdrant: { status: "ok", detail: "reachable" },
        neo4j: { status: "ok", detail: "reachable" },
        worker: { status: "stale", detail: "Latest event 7h ago." }
      }
    });
  });

  it("shows all core dependencies in compact sidebar mode", async () => {
    renderWithQueryClient(<DependencyHealthPanel compact />);

    expect(await screen.findByText("api")).toBeInTheDocument();
    expect(screen.getByText("postgres")).toBeInTheDocument();
    expect(screen.getByText("qdrant")).toBeInTheDocument();
    expect(screen.getByText("neo4j")).toBeInTheDocument();
    expect(screen.getByText("worker")).toBeInTheDocument();
    expect(await screen.findByText("stale")).toBeInTheDocument();
  });
});

function renderWithQueryClient(children: ReactNode) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false }, mutations: { retry: false } }
        })
      }
    >
      {children}
    </QueryClientProvider>
  );
}
