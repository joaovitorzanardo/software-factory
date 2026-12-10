import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Pagination, pageItems } from "./Pagination";

describe("pageItems", () => {
  it.each([
    [1, 5, [1, 2, 3, "gap", 5]],
    [3, 5, [1, 2, 3, 4, 5]],
    [5, 10, [1, "gap", 4, 5, 6, "gap", 10]],
    [10, 10, [1, "gap", 8, 9, 10]],
    [1, 1, [1]],
    [2, 4, [1, 2, 3, 4]],
    [9, 5, [1, "gap", 3, 4, 5]],
  ])("(%i, %i)", (atual, total, esperado) => {
    expect(pageItems(atual, total)).toEqual(esperado);
  });
});

describe("Pagination", () => {
  it("mostra o intervalo", () => {
    const { rerender } = render(<Pagination page={1} pageSize={9} total={42} onPageChange={() => {}} />);
    expect(screen.getByText("Showing 1–9 of 42 issues")).toBeInTheDocument();
    rerender(<Pagination page={5} pageSize={9} total={42} onPageChange={() => {}} />);
    expect(screen.getByText("Showing 37–42 of 42 issues")).toBeInTheDocument();
  });

  it("usa o substantivo informado", () => {
    render(<Pagination page={1} pageSize={9} total={42} noun="runs" onPageChange={() => {}} />);
    expect(screen.getByText("Showing 1–9 of 42 runs")).toBeInTheDocument();
  });

  it("navega e marca a página atual", async () => {
    const onPageChange = vi.fn();
    render(<Pagination page={1} pageSize={9} total={42} onPageChange={onPageChange} />);
    expect(screen.getByRole("navigation", { name: "Pagination" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "1" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("…").closest("button")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "3" }));
    expect(onPageChange).toHaveBeenCalledWith(3);
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(onPageChange).toHaveBeenCalledWith(2);
  });

  it("desabilita Next na última página", () => {
    render(<Pagination page={5} pageSize={9} total={42} onPageChange={() => {}} />);
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
  });

  it("página além do fim", async () => {
    const onPageChange = vi.fn();
    render(<Pagination page={9} pageSize={9} total={42} onPageChange={onPageChange} />);
    expect(screen.getByText("Showing 0 of 42 issues")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    expect(document.querySelector("[aria-current]")).toBeNull();
    const anterior = screen.getByRole("button", { name: "Previous page" });
    expect(anterior).toBeEnabled();
    await userEvent.click(anterior);
    expect(onPageChange).toHaveBeenCalledWith(5);
  });

  it("não renderiza nada sem itens", () => {
    const { container } = render(<Pagination page={1} pageSize={9} total={0} onPageChange={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });
});
