import { formatRemaining } from "./signin";

describe("formatRemaining", () => {
  const agora = new Date("2026-12-11T12:00:00Z");

  it("formats minutes and seconds", () => {
    expect(formatRemaining("2026-12-11T12:14:52Z", agora)).toBe("14:52");
  });

  it("pads seconds", () => {
    expect(formatRemaining("2026-12-11T12:01:05Z", agora)).toBe("1:05");
  });

  it("rounds up partial seconds", () => {
    expect(formatRemaining("2026-12-11T12:00:00.400Z", agora)).toBe("0:01");
  });

  it("never goes negative", () => {
    expect(formatRemaining("2026-12-11T11:59:00Z", agora)).toBe("0:00");
  });
});
