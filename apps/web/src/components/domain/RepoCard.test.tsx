import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RepoCard } from "@/components/domain/RepoCard";
import type { Repo } from "@/lib/api";

describe("RepoCard", () => {
  it("links to the repository detail page", () => {
    render(<RepoCard repo={repo} />);

    expect(screen.getByText("Oh My Codex")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open repo/i })).toHaveAttribute(
      "href",
      "/repos/oh-my-codex"
    );
  });
});

const repo: Repo = {
  repo_id: "oh-my-codex",
  display_name: "Oh My Codex",
  local_path: "/tmp/oh-my-codex",
  upstream_url: "https://github.com/Yeachan-Heo/oh-my-codex",
  read_only: true,
  created_at: "2026-05-08T00:00:00Z",
  updated_at: "2026-05-08T00:00:00Z"
};
