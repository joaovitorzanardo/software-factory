import { render, screen } from "@testing-library/react";
import App from "./App";

const HEALTH = {
  temporal: "ok",
  linear_webhook: { last_received_at: null, recent: false },
  workspace: { projects: 1, new: false },
};

const HEADER = { window: null, needs_you_count: 0, linear_url: null };

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      const corpo = path === "/api/health" ? HEALTH : path === "/api/header" ? HEADER : null;
      return Promise.resolve(new Response(corpo ? JSON.stringify(corpo) : null, { status: corpo ? 200 : 404 }));
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("opens the Overview inside the shell", async () => {
    render(<App />);
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Overview" })).toBeInTheDocument();
    expect(await screen.findByTitle("Connected")).toBeInTheDocument();
  });
});
