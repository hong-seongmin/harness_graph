import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DemoAccessPanel } from "@/components/domain/DemoAccessPanel";

const apiMocks = vi.hoisted(() => ({
  getDemoStatus: vi.fn(),
  unlockDemo: vi.fn()
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    apiClient: {
      ...actual.apiClient,
      getDemoStatus: apiMocks.getDemoStatus,
      unlockDemo: apiMocks.unlockDemo
    }
  };
});

describe("DemoAccessPanel", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    apiMocks.getDemoStatus.mockReset();
    apiMocks.unlockDemo.mockReset();
    apiMocks.getDemoStatus.mockResolvedValue(demoStatus(false));
    apiMocks.unlockDemo.mockResolvedValue({
      unlocked: true,
      message: "ok",
      capabilities: {}
    });
  });

  it("hides the unlock form once demo access is unlocked", async () => {
    renderWithQueryClient(<DemoAccessPanel />);

    expect(await screen.findByText("Read-only")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Demo code")).toBeInTheDocument();
    expect(await screen.findByText("25% used today")).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("Demo code"), {
      target: { value: "test-demo-code" }
    });
    fireEvent.click(screen.getByRole("button", { name: "Unlock" }));

    await waitFor(() => expect(apiMocks.unlockDemo).toHaveBeenCalledWith("test-demo-code"));
    expect(await screen.findByText("Unlocked")).toBeInTheDocument();
    expect(screen.getByText("Quota 25% used today")).toBeInTheDocument();
    expect(screen.queryByText(/AI unlocked/)).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Demo code")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change code" })).toBeInTheDocument();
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

function demoStatus(unlocked: boolean) {
  return {
    mode: "demo",
    read_only: true,
    unlocked,
    daily_openai_usd_cap: 2,
    daily_openai_usd_used: 0.5,
    capabilities: {}
  };
}
