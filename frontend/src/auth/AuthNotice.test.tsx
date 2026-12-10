import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { apiGet } from "../api/client";
import { usePolling } from "../api/usePolling";
import { AuthProvider, useAuth } from "./AuthContext";
import { AuthNotice } from "./AuthNotice";

const fetchMock = vi.fn();

function resposta(status: number, corpo?: unknown): Response {
  return new Response(corpo === undefined ? null : JSON.stringify(corpo), { status });
}

function Consumidor() {
  const { authEpoch } = useAuth();
  const { data } = usePolling((s) => apiGet<{ ok: boolean }>("/api/header", s), 60000, [authEpoch]);
  return <div>{data ? "carregado" : "vazio"}</div>;
}

function Tela() {
  return (
    <AuthProvider>
      <AuthNotice />
      <Consumidor />
    </AuthProvider>
  );
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AuthNotice", () => {
  it("hidden while authorized", async () => {
    fetchMock.mockResolvedValue(resposta(200, { ok: true }));
    render(<Tela />);
    await screen.findByText("carregado");
    expect(screen.queryByText("Sign in to the factory")).not.toBeInTheDocument();
  });

  it("shows the notice after a 401", async () => {
    fetchMock.mockResolvedValue(resposta(401));
    render(<Tela />);
    expect(await screen.findByText("Sign in to the factory")).toBeInTheDocument();
    expect(screen.getByLabelText("FACTORY_API_TOKEN")).toHaveAttribute("type", "password");
  });

  it("wrong token shows an error", async () => {
    fetchMock.mockResolvedValue(resposta(401));
    render(<Tela />);
    await userEvent.type(await screen.findByLabelText("FACTORY_API_TOKEN"), "ruim");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Invalid token.")).toBeInTheDocument();
  });

  it("network failure shows the unreachable error", async () => {
    fetchMock.mockImplementation((path: string) =>
      path === "/api/session" ? Promise.reject(new TypeError("rede")) : Promise.resolve(resposta(401)),
    );
    render(<Tela />);
    await userEvent.type(await screen.findByLabelText("FACTORY_API_TOKEN"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Could not reach the factory API.")).toBeInTheDocument();
  });

  it("after sign-in clears the notice and refetches", async () => {
    let logado = false;
    fetchMock.mockImplementation((path: string) => {
      if (path === "/api/session") {
        logado = true;
        return Promise.resolve(resposta(204));
      }
      return Promise.resolve(logado ? resposta(200, { ok: true }) : resposta(401));
    });
    render(<Tela />);
    await userEvent.type(await screen.findByLabelText("FACTORY_API_TOKEN"), "certo");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.queryByText("Sign in to the factory")).not.toBeInTheDocument());
    expect(await screen.findByText("carregado")).toBeInTheDocument();
    const chamadasHeader = fetchMock.mock.calls.filter(([p]) => p === "/api/header");
    expect(chamadasHeader.length).toBeGreaterThanOrEqual(2);
  });
});
