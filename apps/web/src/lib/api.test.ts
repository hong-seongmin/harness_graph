import { describe, expect, it, vi } from "vitest";

import { ApiNetworkError, createApiClient } from "@/lib/api";

describe("createApiClient", () => {
  it("lists repos from the configured API base URL", async () => {
    const fetcher = vi.fn(async () =>
      jsonResponse([{ repo_id: "oh-my-codex", display_name: "OMX" }])
    );
    const client = createApiClient({
      baseUrl: "http://api.test/",
      fetcher: fetcher as unknown as typeof fetch
    });

    const repos = await client.listRepos();

    expect(fetcher).toHaveBeenCalledWith("http://api.test/api/repos", expect.any(Object));
    expect(repos[0].repo_id).toBe("oh-my-codex");
  });

  it("checks health through the API-prefixed route for tunnel deployments", async () => {
    const fetcher = vi.fn(async () => jsonResponse({ status: "ok", service: "harnessGraph API" }));
    const client = createApiClient({
      baseUrl: "http://api.test",
      fetcher: fetcher as unknown as typeof fetch
    });

    await client.getHealth();

    expect(fetcher).toHaveBeenCalledWith("http://api.test/api/health", expect.any(Object));
  });

  it("sends write requests with demo session headers but without secrets", async () => {
    const fetcher = vi.fn(async () => jsonResponse({ run_id: "run-1", status: "queued" }));
    const client = createApiClient({
      baseUrl: "http://api.test",
      fetcher: fetcher as unknown as typeof fetch
    });

    await client.analyzeRepo("superpowers");

    const calls = fetcher.mock.calls as unknown as Array<[string, RequestInit]>;
    const [, init] = calls[0];
    expect([...(init.headers as Headers).keys()].sort()).toEqual([
      "accept",
      "x-harnessgraph-demo-session"
    ]);
    expect((init.headers as Headers).has("x-harnessgraph-demo-code")).toBe(false);
    expect(calls[0][0]).toBe("http://api.test/api/repos/superpowers/analyze");
  });

  it("throws ApiError with backend detail", async () => {
    const fetcher = vi.fn(async () => jsonResponse({ detail: "Qdrant is unavailable." }, 503));
    const client = createApiClient({
      baseUrl: "http://api.test",
      fetcher: fetcher as unknown as typeof fetch
    });

    await expect(client.getHealth()).rejects.toMatchObject({
      status: 503,
      message: "Qdrant is unavailable."
    });
  });

  it("throws ApiNetworkError with API diagnostics when fetch fails", async () => {
    const fetcher = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    const client = createApiClient({
      baseUrl: "http://api.test",
      fetcher: fetcher as unknown as typeof fetch
    });

    await expect(client.listRepos()).rejects.toMatchObject({
      name: "ApiNetworkError",
      baseUrl: "http://api.test",
      path: "/api/repos",
      message: expect.stringContaining("NEXT_PUBLIC_API_BASE_URL")
    });
    await expect(client.listRepos()).rejects.toBeInstanceOf(ApiNetworkError);
  });

  it("sends investigate requests explicitly", async () => {
    const fetcher = vi.fn(async () => jsonResponse({ hits: [], repo_id: "omx" }));
    const client = createApiClient({
      baseUrl: "http://api.test",
      fetcher: fetcher as unknown as typeof fetch
    });

    await client.investigateSearch({
      repo_id: "omx",
      query: "review gate",
      output_mode: "find_evidence",
      limit: 8
    });

    const calls = fetcher.mock.calls as unknown as Array<[string, RequestInit]>;
    expect(JSON.parse(calls[0][1].body as string)).toEqual({
      repo_id: "omx",
      query: "review gate",
      output_mode: "find_evidence",
      limit: 8
    });
    expect(calls[0][0]).toBe("http://api.test/api/search/investigate");
  });

  it("calls current product endpoints with explicit types", async () => {
    const fetcher = vi.fn(async () => jsonResponse({ hits: [] }));
    const client = createApiClient({
      baseUrl: "http://api.test",
      fetcher: fetcher as unknown as typeof fetch
    });

    await client.getDashboardSummary();
    await client.getEvidence("evidence-1");
    await client.getRepoOperationProjection("omx");
    await client.getRepoAnalystBrief("omx");
    await client.getRepoEvolutionStages("omx");
    await client.getRepoEvolutionLanes("omx");
    await client.investigateSearch({
      repo_id: "omx",
      query: "delegation",
      output_mode: "answer"
    });

    const calls = fetcher.mock.calls as unknown as Array<[string, RequestInit]>;
    expect(calls.map(([url]) => url)).toEqual([
      "http://api.test/api/dashboard/analyst-summary",
      "http://api.test/api/evidence/evidence-1",
      "http://api.test/api/repos/omx/operation-projection",
      "http://api.test/api/repos/omx/analyst-brief",
      "http://api.test/api/repos/omx/evolution-stages",
      "http://api.test/api/repos/omx/evolution-lanes",
      "http://api.test/api/search/investigate"
    ]);
  });
});

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" }
  });
}
