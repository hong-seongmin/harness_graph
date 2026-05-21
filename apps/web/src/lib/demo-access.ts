const DEMO_CODE_KEY = "harnessgraph:demo-unlock-code";
const DEMO_SESSION_KEY = "harnessgraph:demo-session-id";

let demoUnlockCode = readSessionValue(DEMO_CODE_KEY);
let demoSessionId = readSessionValue(DEMO_SESSION_KEY);

export function setDemoUnlockCode(code: string) {
  demoUnlockCode = code.trim();
  writeSessionValue(DEMO_CODE_KEY, demoUnlockCode);
}

export function clearDemoUnlockCode() {
  demoUnlockCode = "";
  removeSessionValue(DEMO_CODE_KEY);
}

export function getDemoUnlockHeaders() {
  if (!demoSessionId) {
    demoSessionId = createDemoSessionId();
    writeSessionValue(DEMO_SESSION_KEY, demoSessionId);
  }
  if (!demoUnlockCode) {
    demoUnlockCode = readSessionValue(DEMO_CODE_KEY);
  }
  const headers: Record<string, string> = {
    "X-HarnessGraph-Demo-Session": demoSessionId
  };
  if (demoUnlockCode) headers["X-HarnessGraph-Demo-Code"] = demoUnlockCode;
  return headers;
}

function createDemoSessionId() {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return Math.random().toString(36).slice(2);
}

function readSessionValue(key: string) {
  if (typeof window === "undefined") return "";
  try {
    return window.sessionStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function writeSessionValue(key: string, value: string) {
  if (typeof window === "undefined") return;
  try {
    if (value) window.sessionStorage.setItem(key, value);
    else window.sessionStorage.removeItem(key);
  } catch {
    // Session storage can be unavailable in strict browser privacy modes.
  }
}

function removeSessionValue(key: string) {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(key);
  } catch {
    // Session storage can be unavailable in strict browser privacy modes.
  }
}
