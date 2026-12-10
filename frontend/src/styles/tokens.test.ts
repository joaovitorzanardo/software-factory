const TOKEN_NAMES = [
  "bg-canvas", "bg-surface", "bg-raised", "bg-control", "bg-badge", "bg-row",
  "border-default", "border-divider", "border-hover",
  "text-primary", "text-secondary", "text-muted",
  "brand-accent", "brand-selected",
  "status-running", "status-running-bg", "status-attention", "status-attention-bg",
  "status-danger", "status-danger-bg", "status-success", "status-success-bg",
  "status-neutral", "status-pending",
  "line-connector",
  "chart-planning", "chart-implementation", "chart-review",
  "chart-input", "chart-cache", "chart-output",
  "focus-ring", "overlay",
].map((n) => `--color-${n}`);

const sources = import.meta.glob("/src/**/*.{ts,tsx,css}", {
  query: "?raw",
  eager: true,
  import: "default",
}) as Record<string, string>;

describe("tokens", () => {
  it("no hex colors outside tokens.css", () => {
    const offenders = Object.entries(sources)
      .filter(([path]) => !path.endsWith("/src/styles/tokens.css") && !path.endsWith("/src/styles/tokens.test.ts"))
      .filter(([, content]) => /#[0-9a-fA-F]{3,8}\b/.test(content))
      .map(([path]) => path);
    expect(offenders, `hex fora de tokens.css em: ${offenders.join(", ")}`).toEqual([]);
  });

  it("defines every Figma color token", () => {
    const css = sources["/src/styles/tokens.css"];
    expect(css).toBeDefined();
    const missing = TOKEN_NAMES.filter((name) => !css.includes(`${name}:`));
    expect(missing).toEqual([]);
    expect(TOKEN_NAMES).toHaveLength(33);
  });
});
