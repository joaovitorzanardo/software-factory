import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import type { SearchItem } from "../api/types";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { SearchBox } from "./SearchBox";

const fetchMock = vi.fn();

function item(identifier: string, title: string): SearchItem {
  return { identifier, title, project: null, state: null };
}

function responde(items: SearchItem[]) {
  fetchMock.mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ items }), { status: 200 })));
}

// Rota de teste: mostra o pathname atual para afirmar a navegação.
function Onde() {
  return <div data-testid="pathname">{useLocation().pathname}</div>;
}

function renderBusca() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <SearchBox />
      <input aria-label="other input" />
      <textarea aria-label="other textarea" />
      <Routes>
        <Route path="*" element={<Onde />} />
      </Routes>
    </MemoryRouter>,
  );
}

function campo(): HTMLInputElement {
  return screen.getByPlaceholderText("Search issues…");
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SearchBox", () => {
  it("shows the slash hint", () => {
    renderBusca();
    expect(screen.getByText("/", { selector: "kbd" })).toBeInTheDocument();
  });

  it("slash focuses the search", async () => {
    const user = userEvent.setup();
    renderBusca();
    expect(document.activeElement).toBe(document.body);
    await user.keyboard("/");
    expect(campo()).toHaveFocus();
    expect(campo()).toHaveValue("");

    await user.click(screen.getByLabelText("other input"));
    await user.keyboard("/");
    expect(screen.getByLabelText("other input")).toHaveValue("/");
    expect(campo()).not.toHaveFocus();

    await user.click(screen.getByLabelText("other textarea"));
    await user.keyboard("/");
    expect(screen.getByLabelText("other textarea")).toHaveValue("/");
  });

  it("exact identifier opens the detail", async () => {
    const user = userEvent.setup();
    responde([item("PER-12", "Header"), item("PER-120", "Outra")]);
    renderBusca();
    await user.type(campo(), "per-12");
    expect(fetchMock).not.toHaveBeenCalled();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.getByTestId("pathname")).toHaveTextContent("/executions/PER-12"));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/search?q=per-12");
    expect(campo()).toHaveValue("");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("several matches show a list", async () => {
    const user = userEvent.setup();
    responde([item("PER-3", "Fix login"), item("PER-9", "Login page")]);
    renderBusca();
    await user.type(campo(), "login{Enter}");
    const lista = await screen.findByRole("listbox");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/search?q=login");
    const opcoes = screen.getAllByRole("option");
    expect(opcoes.map((o) => o.textContent)).toEqual(["PER-3 · Fix login", "PER-9 · Login page"]);
    expect(screen.getByTestId("pathname")).toHaveTextContent(/^\/$/);

    await user.keyboard("{Escape}");
    expect(lista).not.toBeInTheDocument();

    await user.keyboard("{Enter}");
    await user.click(await screen.findByRole("option", { name: "PER-9 · Login page" }));
    expect(screen.getByTestId("pathname")).toHaveTextContent("/executions/PER-9");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(campo()).toHaveValue("");
  });

  it("no match", async () => {
    const user = userEvent.setup();
    responde([]);
    renderBusca();
    await user.type(campo(), "zzz{Enter}");
    // Estado vazio fora do listbox, como status.
    expect(await screen.findByRole("status")).toHaveTextContent("No issues found");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(campo()).toHaveAttribute("aria-expanded", "false");
  });

  it("arrow keys pick an option and Enter opens it", async () => {
    const user = userEvent.setup();
    responde([item("PER-3", "Fix login"), item("PER-9", "Login page")]);
    renderBusca();
    await user.type(campo(), "login{Enter}");
    await screen.findByRole("listbox");
    expect(campo()).toHaveAttribute("role", "combobox");
    expect(campo()).toHaveAttribute("aria-expanded", "true");
    expect(campo()).toHaveAttribute("aria-controls", screen.getByRole("listbox").id);
    expect(campo()).not.toHaveAttribute("aria-activedescendant");

    await user.keyboard("{ArrowDown}{ArrowDown}");
    const segunda = screen.getByRole("option", { name: "PER-9 · Login page" });
    expect(segunda).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("option", { name: "PER-3 · Fix login" })).toHaveAttribute("aria-selected", "false");
    expect(campo()).toHaveAttribute("aria-activedescendant", segunda.id);

    await user.keyboard("{ArrowUp}");
    expect(screen.getByRole("option", { name: "PER-3 · Fix login" })).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{ArrowDown}{Enter}");
    expect(screen.getByTestId("pathname")).toHaveTextContent("/executions/PER-9");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(campo()).toHaveValue("");
  });

  it("typing again drops a stale search", async () => {
    const user = userEvent.setup();
    let responder: (r: Response) => void = () => {};
    fetchMock.mockImplementation(() => new Promise<Response>((r) => (responder = r)));
    renderBusca();
    await user.type(campo(), "per-12{Enter}");
    await user.type(campo(), "3");
    responder(new Response(JSON.stringify({ items: [item("PER-12", "Header")] }), { status: 200 }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    // Dá tempo da resposta velha chegar: ela não navega nem limpa o campo.
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.getByTestId("pathname")).toHaveTextContent(/^\/$/);
    expect(campo()).toHaveValue("per-123");
  });

  it("empty query does nothing", async () => {
    const user = userEvent.setup();
    renderBusca();
    await user.click(campo());
    await user.keyboard("{Enter}");
    await user.type(campo(), "   {Enter}");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("slash does not steal focus from an open dialog, but works once it is closed", async () => {
    const { rerender } = render(
      <MemoryRouter>
        <SearchBox />
        <ConfirmDialog open title="T" description="D" confirmLabel="Stop" tone="danger" onConfirm={() => {}} onCancel={() => {}} />
      </MemoryRouter>,
    );
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    await userEvent.keyboard("/");
    expect(campo()).not.toHaveFocus();
    rerender(
      <MemoryRouter>
        <SearchBox />
        <ConfirmDialog open={false} title="T" description="D" confirmLabel="Stop" tone="danger" onConfirm={() => {}} onCancel={() => {}} />
      </MemoryRouter>,
    );
    await userEvent.keyboard("/");
    expect(campo()).toHaveFocus();
  });
});
