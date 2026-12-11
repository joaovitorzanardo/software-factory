import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ToastProvider } from "../../components/Toast";
import { CopyButton } from "./CopyButton";

function montar() {
  render(
    <ToastProvider>
      <CopyButton value="ABCD-1234" label="Copy code" copiedMessage="Code copied" />
    </ToastProvider>,
  );
}

describe("CopyButton", () => {
  afterEach(() => {
    Object.assign(navigator, { clipboard: undefined });
  });

  it("copia o valor e mostra o toast", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    montar();
    await userEvent.click(screen.getByRole("button", { name: "Copy code" }));
    expect(writeText).toHaveBeenCalledWith("ABCD-1234");
    expect(await screen.findByText("Code copied")).toBeInTheDocument();
  });

  it("mostra erro quando o clipboard falha", async () => {
    Object.assign(navigator, { clipboard: { writeText: vi.fn().mockRejectedValue(new Error("negado")) } });
    montar();
    await userEvent.click(screen.getByRole("button", { name: "Copy code" }));
    expect(await screen.findByText("Couldn't copy")).toBeInTheDocument();
    expect(screen.queryByText("Code copied")).not.toBeInTheDocument();
  });

  it("mostra erro quando navigator.clipboard não existe", async () => {
    Object.assign(navigator, { clipboard: undefined });
    montar();
    await userEvent.click(screen.getByRole("button", { name: "Copy code" }));
    expect(await screen.findByText("Couldn't copy")).toBeInTheDocument();
  });
});
