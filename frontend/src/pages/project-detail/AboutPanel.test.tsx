import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AboutPanel } from "./AboutPanel";
import type { About } from "./types";

const about: About = {
  description: "Atlas is the core of the platform.",
  links: { linear: "https://linear.app/acme/project/atlas", repo: "https://github.com/acme/atlas" },
  test_command: "npm test",
  labels: ["Feature", "Bug"],
};

describe("AboutPanel", () => {
  it("mostra descrição e os quatro fatos", () => {
    render(<AboutPanel about={about} name="Atlas" prefix="ATL" />);
    expect(screen.getByRole("heading", { name: "About" })).toBeInTheDocument();
    expect(screen.getByText("Atlas is the core of the platform.")).toBeInTheDocument();
    const linear = screen.getByRole("link", { name: "Atlas · ATL ↗" });
    expect(linear).toHaveAttribute("href", about.links.linear);
    expect(linear).toHaveAttribute("target", "_blank");
    const repo = screen.getByRole("link", { name: "github.com/acme/atlas ↗" });
    expect(repo).toHaveAttribute("href", about.links.repo);
    expect(repo).toHaveAttribute("target", "_blank");
    expect(screen.getByText("Linear")).toBeInTheDocument();
    expect(screen.getByText("Repository")).toBeInTheDocument();
    expect(screen.getByText("Test command")).toBeInTheDocument();
    expect(screen.getByText("npm test")).toBeInTheDocument();
    expect(screen.getByText("Labels that trigger")).toBeInTheDocument();
    expect(screen.getByText("Feature, Bug")).toBeInTheDocument();
  });

  it("tudo nulo vira traço, sem descrição nem links", () => {
    const { container } = render(
      <AboutPanel about={{ description: null, links: { linear: null, repo: null }, test_command: null, labels: [] }} name="Atlas" prefix={null} />,
    );
    expect(screen.getAllByText("—")).toHaveLength(4);
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(container.querySelector("p")).toBeNull();
    expect(container.textContent).not.toMatch(/null|undefined|NaN/);
  });
});
