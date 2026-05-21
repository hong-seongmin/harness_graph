import { beforeEach, describe, expect, it } from "vitest";

import { clearDemoUnlockCode, getDemoUnlockHeaders, setDemoUnlockCode } from "@/lib/demo-access";

describe("demo access headers", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    clearDemoUnlockCode();
  });

  it("persists unlock code and session id in session storage", () => {
    setDemoUnlockCode(" test-demo-code ");

    const first = getDemoUnlockHeaders();
    const second = getDemoUnlockHeaders();

    expect(first["X-HarnessGraph-Demo-Code"]).toBe("test-demo-code");
    expect(window.sessionStorage.getItem("harnessgraph:demo-unlock-code")).toBe("test-demo-code");
    expect(second["X-HarnessGraph-Demo-Session"]).toBe(first["X-HarnessGraph-Demo-Session"]);
    expect(window.sessionStorage.getItem("harnessgraph:demo-session-id")).toBe(
      first["X-HarnessGraph-Demo-Session"]
    );
  });

  it("clears unlock code without rotating the browser session", () => {
    setDemoUnlockCode("test-demo-code");
    const sessionId = getDemoUnlockHeaders()["X-HarnessGraph-Demo-Session"];

    clearDemoUnlockCode();
    const headers = getDemoUnlockHeaders();

    expect(headers["X-HarnessGraph-Demo-Code"]).toBeUndefined();
    expect(headers["X-HarnessGraph-Demo-Session"]).toBe(sessionId);
    expect(window.sessionStorage.getItem("harnessgraph:demo-unlock-code")).toBeNull();
  });
});
