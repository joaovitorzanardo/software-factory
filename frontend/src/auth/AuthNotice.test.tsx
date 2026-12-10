import { act, render, screen, waitFor } from "@testing-library/react";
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

  it("late 401 from a request started before sign-in does not bring the notice back", async () => {
    const pendentes: Array<(r: Response) => void> = [];
    let chamadas = 0;
    fetchMock.mockImplementation((path: string) => {
      if (path === "/api/session") return Promise.resolve(resposta(204));
      chamadas += 1;
      // 1a chamada (polling): 401 e mostra o aviso; 2a: fica pendente (iniciada antes do login);
      // as demais (recarga após o login) respondem 200.
      if (chamadas === 1) return Promise.resolve(resposta(401));
      if (chamadas === 2) return new Promise<Response>((r) => pendentes.push(r));
      return Promise.resolve(resposta(200, { ok: true }));
    });
    render(<Tela />);
    await userEvent.type(await screen.findByLabelText("FACTORY_API_TOKEN"), "certo");
    let antiga: Promise<unknown> = Promise.resolve();
    act(() => {
      antiga = apiGet("/api/header").catch(() => {});
    });
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.queryByText("Sign in to the factory")).not.toBeInTheDocument());
    await act(async () => {
      pendentes[0](resposta(401));
      await antiga;
    });
    expect(screen.queryByText("Sign in to the factory")).not.toBeInTheDocument();
  });
});

describe("AuthNotice mid-use", () => {
  it("keeps data on a 401 mid-use and recovers after sign-in without remount", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let modo: "ok" | "expirado" = "ok";
      let valor = "um";
      fetchMock.mockImplementation((path: string) => {
        if (path === "/api/session") {
          modo = "ok";
          valor = "dois";
          return Promise.resolve(resposta(204));
        }
        return Promise.resolve(modo === "ok" ? resposta(200, { v: valor }) : resposta(401));
      });
      function Dados() {
        const { authEpoch } = useAuth();
        const { data } = usePolling((s) => apiGet<{ v: string }>("/api/header", s), 30000, [authEpoch]);
        return <div>{data ? `dado ${data.v}` : "vazio"}</div>;
      }
      render(
        <AuthProvider>
          <AuthNotice />
          <Dados />
        </AuthProvider>,
      );
      expect(await screen.findByText("dado um")).toBeInTheDocument();
      modo = "expirado";
      await act(async () => {
        await vi.advanceTimersByTimeAsync(30000);
      });
      expect(await screen.findByText("Sign in to the factory")).toBeInTheDocument();
      expect(screen.getByText("dado um")).toBeInTheDocument();
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      await user.type(screen.getByLabelText("FACTORY_API_TOKEN"), "certo");
      await user.click(screen.getByRole("button", { name: "Sign in" }));
      await waitFor(() => expect(screen.queryByText("Sign in to the factory")).not.toBeInTheDocument());
      expect(await screen.findByText("dado dois")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});
