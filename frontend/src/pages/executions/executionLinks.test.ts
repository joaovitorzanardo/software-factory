import { describe, expect, it } from "vitest";
import { diffUrl, prUrl } from "./executionLinks";

const links = (parte: Partial<{ pr: string | null; compare: string | null }>) => ({
  linear: null,
  pr: null,
  branch: null,
  compare: null,
  temporal: null,
  ...parte,
});

describe("diffUrl", () => {
  it("usa a aba de arquivos do PR", () => {
    expect(diffUrl({ links: links({ pr: "https://github.com/o/r/pull/142" }) })).toBe("https://github.com/o/r/pull/142/files");
  });
  it("sem PR cai para o compare", () => {
    expect(diffUrl({ links: links({ compare: "https://github.com/o/r/compare/main...b" }) })).toBe("https://github.com/o/r/compare/main...b");
  });
  it("sem PR e sem compare devolve null", () => {
    expect(diffUrl({ links: links({}) })).toBeNull();
  });
});

describe("prUrl", () => {
  it("prefere links.pr", () => {
    const pr = { number: 1, url: "https://github.com/o/r/pull/1", state: "open" };
    expect(prUrl({ links: links({ pr: "https://github.com/o/r/pull/2" }), pr })).toBe("https://github.com/o/r/pull/2");
  });
  it("cai para pr.url", () => {
    const pr = { number: 1, url: "https://github.com/o/r/pull/1", state: "open" };
    expect(prUrl({ links: links({}), pr })).toBe("https://github.com/o/r/pull/1");
  });
  it("sem nenhum devolve null", () => {
    expect(prUrl({ links: links({}), pr: null })).toBeNull();
    expect(prUrl({ links: links({}), pr: { number: 1, url: null, state: null } })).toBeNull();
  });
});
