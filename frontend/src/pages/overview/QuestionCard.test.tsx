import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { QuestionCard } from "./QuestionCard";
import type { NeedsYouItem } from "./types";

const now = new Date("2026-12-10T12:00:00Z");
const item: NeedsYouItem = {
  identifier: "COM-89", issue_id: "u1", comment_id: "c1", title: "Fix checkout timeout", stage: "implement",
  waiting_since: "2026-12-08T12:00:00Z", text: "Mock or fix?", reason_text: "The analysis needs a decision",
  expires_at: "2026-12-15T12:00:00Z", expires_soon: false, merge_approval: false, answerable: true,
  reason: null, created_at: null, files: [], sha: null, sha_short: null,
};
const onAnswer = vi.fn();
const onApproveMerge = vi.fn();
function montar(extra: Partial<NeedsYouItem> = {}, temporalDown = false) {
  return render(
    <MemoryRouter>
      <QuestionCard item={{ ...item, ...extra }} now={now} temporalDown={temporalDown} onAnswer={onAnswer} onApproveMerge={onApproveMerge} />
    </MemoryRouter>,
  );
}
const card = () => screen.getByTestId("question-card");

beforeEach(() => vi.clearAllMocks());

describe("QuestionCard", () => {
  it("shows the question and links to the execution", () => {
    montar();
    for (const t of ["COM-89", "The analysis needs a decision", "Implementation", "waiting 2d · times out in 5d"]) {
      expect(screen.getByText(t)).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: "Fix checkout timeout" })).toHaveAttribute("href", "/executions/COM-89");
    expect(card()).not.toHaveAttribute("data-urgent");
  });
  it("is urgent when the API says so", () => {
    montar({ expires_soon: true });
    expect(card()).toHaveAttribute("data-urgent", "true");
  });
  it("calls onAnswer; no approve button without merge approval", async () => {
    montar();
    await userEvent.click(screen.getByRole("button", { name: "Answer" }));
    expect(onAnswer).toHaveBeenCalledWith(item);
    expect(screen.queryByRole("button", { name: "Approve merge" })).toBeNull();
  });
  const merge = { merge_approval: true, sha: "a1b2c3d4e5", sha_short: "a1b2c3d" };
  it("merge approval shows only Approve merge", async () => {
    montar(merge);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Approve merge"]);
    await userEvent.click(screen.getByRole("button", { name: "Approve merge" }));
    expect(onApproveMerge).toHaveBeenCalledTimes(1);
  });
  it("merge approval without sha shows no button", () => {
    montar({ merge_approval: true });
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });
  it("disables the actions while Temporal is down", () => {
    montar({ ...merge, answerable: false }, true);
    for (const b of screen.getAllByRole("button")) expect(b).toBeDisabled();
    expect(screen.getAllByRole("button")).toHaveLength(1);
  });
  it("hides the actions of an orphan question", () => {
    montar({ ...merge, answerable: false });
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });
  it("stays readable without title, reason and stage", () => {
    const { container } = montar({ title: null, reason_text: null, stage: null });
    expect(screen.getByRole("link", { name: "COM-89" })).toBeInTheDocument();
    expect(screen.getByText("Mock or fix?")).toBeInTheDocument();
    expect(container).not.toHaveTextContent("null");
  });
});
