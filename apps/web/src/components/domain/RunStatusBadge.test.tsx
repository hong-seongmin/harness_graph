import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RunStatusBadge } from "@/components/domain/RunStatusBadge";

describe("RunStatusBadge", () => {
  it("renders the run status", () => {
    render(<RunStatusBadge status="succeeded" />);
    expect(screen.getByText("succeeded")).toBeInTheDocument();
  });
});
