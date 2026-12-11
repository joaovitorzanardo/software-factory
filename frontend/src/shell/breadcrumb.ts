import { PAGES } from "./pages";

const RAIZ = "Factory";

function decodificar(segmento: string): string {
  try {
    return decodeURIComponent(segmento);
  } catch {
    // Escape malformado: mostra como veio na URL.
    return segmento;
  }
}

// Trilha do header a partir do pathname; as rotas são as mesmas do App.
export function breadcrumb(pathname: string): string[] {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, "") || "/" : pathname;
  const pagina = Object.values(PAGES).find((p) => p.path === path);
  // Settings só tem a aba AI providers por enquanto.
  if (path === PAGES.settings.path) return [RAIZ, PAGES.settings.label, "AI providers"];
  if (pagina) return [RAIZ, pagina.label];
  // Página de exemplo dos componentes: fora de PAGES, porque não aparece na sidebar.
  if (path === "/components") return [RAIZ, "Components"];
  // Detalhe: `<página>/<id>` para execuções e projetos.
  for (const base of [PAGES.executions, PAGES.projects]) {
    const prefixo = `${base.path}/`;
    if (path.startsWith(prefixo)) {
      const ref = path.slice(prefixo.length);
      if (ref && !ref.includes("/")) return [RAIZ, base.label, decodificar(ref)];
    }
  }
  return [RAIZ, "Not found"];
}
