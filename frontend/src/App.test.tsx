import { render, screen } from "@testing-library/react";
import App from "./App";

const HEALTH = {
  temporal: "ok",
  linear_webhook: { last_received_at: null, recent: false },
  workspace: { projects: 1, new: false },
};

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) =>
      Promise.resolve(
        new Response(
          JSON.stringify(
            path === "/api/health" ? HEALTH : { window: null, needs_you_count: 0, linear_url: null },
          ),
          { status: 200 },
        ),
      ),
    ),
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
