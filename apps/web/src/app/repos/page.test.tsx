import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ReposPage from "@/app/repos/page";

const apiMocks = vi.hoisted(() => ({
  listRepos: vi.fn(),
  listRunSummaries: vi.fn(),
  createRepo: vi.fn()
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    apiClient: {
      listRepos: apiMocks.listRepos,
      listRunSummaries: apiMocks.listRunSummaries,
      createRepo: apiMocks.createRepo
    }
  };
});

describe("ReposPage", () => {
  beforeEach(() => {
    apiMocks.listRepos.mockReset();
    apiMocks.listRunSummaries.mockReset();
    apiMocks.createRepo.mockReset();
    apiMocks.listRepos.mockResolvedValue([]);
    apiMocks.listRunSummaries.mockResolvedValue([]);
    apiMocks.createRepo.mockResolvedValue({
      repo_id: "oh-my-claudecode",
      display_name: "Oh My Claudecode",
      local_path: "/workspace/data/repos/oh-my-claudecode",
      upstream_url: "https://github.com/yeachan-heo/oh-my-claudecode.git",
      read_only: true,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z"
    });
  });

  it("registers a repository from only a GitHub URL", async () => {
    renderReposPage();

    const registerButton = screen.getByRole("button", { name: /^register$/i });
    expect(registerButton).toBeDisabled();

    fireEvent.change(screen.getByLabelText("GitHub repository URL"), {
      target: { value: "https://github.com/yeachan-heo/oh-my-claudecode" }
    });

    expect(await screen.findByText("oh-my-claudecode")).toBeInTheDocument();
    await waitFor(() => expect(registerButton).not.toBeDisabled());
    fireEvent.click(registerButton);

    await waitFor(() =>
      expect(apiMocks.createRepo).toHaveBeenCalledWith({
        upstream_url: "https://github.com/yeachan-heo/oh-my-claudecode",
        repo_id: null,
        display_name: null,
        local_path: null
      })
    );
  });
});

function renderReposPage() {
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false }, mutations: { retry: false } }
        })
      }
    >
      <ReposPage />
    </QueryClientProvider>
  );
}
