import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { FileMapTable } from "@/components/domain/FileMapTable";

describe("FileMapTable", () => {
  it("renders source path and line-level metadata columns", () => {
    render(
      <FileMapTable
        files={[
          {
            path: "skills/example/SKILL.md",
            likely_category: "skills",
            extension: ".md",
            size_bytes: 128,
            is_markdown: true
          }
        ]}
      />
    );

    expect(screen.getByText("skills/example/SKILL.md")).toBeInTheDocument();
    expect(screen.getByText("skills")).toBeInTheDocument();
  });
});
