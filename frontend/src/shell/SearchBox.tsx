import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router";
import { apiGet } from "../api/client";
import type { SearchItem, SearchResponse } from "../api/types";
import { executionPath } from "./pages";
import styles from "./SearchBox.module.css";

// Com o foco num campo de texto, "/" é digitado normalmente.
function editando(alvo: EventTarget | null): boolean {
  if (!(alvo instanceof HTMLElement)) return false;
  return alvo.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(alvo.tagName);
}

// Busca por identificador: só no Enter. Match exato abre o detalhe; senão, lista
// operável pelo teclado (setas movem a opção ativa, Enter abre).
export function SearchBox() {
  const navigate = useNavigate();
  const campo = useRef<HTMLInputElement>(null);
  const pedido = useRef<AbortController | null>(null);
  const [texto, setTexto] = useState("");
  const [resultados, setResultadosState] = useState<SearchItem[] | null>(null);
  const [ativo, setAtivo] = useState(-1);
  const listaId = useId();
  const opcaoId = (i: number) => `${listaId}-opcao-${i}`;
  const listaAberta = resultados !== null && resultados.length > 0;

  // Toda troca de resultados zera a opção ativa.
  function setResultados(itens: SearchItem[] | null) {
    setResultadosState(itens);
    setAtivo(-1);
  }

  // Atalho "/" de qualquer lugar fora de um campo de texto.
  useEffect(() => {
    function aoTeclar(ev: globalThis.KeyboardEvent) {
      if (ev.key !== "/" || ev.ctrlKey || ev.metaKey || ev.altKey || editando(ev.target)) return;
      // Diálogo modal aberto: o foco fica nele.
      if (document.querySelector('[aria-modal="true"]')) return;
      ev.preventDefault();
      campo.current?.focus();
    }
    document.addEventListener("keydown", aoTeclar);
    return () => document.removeEventListener("keydown", aoTeclar);
  }, []);

  // Desmontou: cancela a busca em voo.
  useEffect(() => () => pedido.current?.abort(), []);

  function abrir(identifier: string) {
    pedido.current?.abort();
    setTexto("");
    setResultados(null);
    navigate(executionPath(identifier));
  }

  async function buscar() {
    const q = texto.trim();
    if (!q) return;
    pedido.current?.abort();
    const controle = new AbortController();
    pedido.current = controle;
    try {
      const { items } = await apiGet<SearchResponse>(`/api/search?q=${encodeURIComponent(q)}`, controle.signal);
      if (controle.signal.aborted) return;
      const exato = items.find((i) => i.identifier.toLowerCase() === q.toLowerCase());
      if (exato) abrir(exato.identifier);
      else setResultados(items);
    } catch {
      // Erro ou 401 (o aviso de login cuida dele): sem lista.
      if (!controle.signal.aborted) setResultados(null);
    }
  }

  function aoTeclarNoCampo(ev: KeyboardEvent<HTMLInputElement>) {
    if (ev.key === "Enter") {
      ev.preventDefault();
      if (listaAberta && ativo >= 0) abrir(resultados[ativo].identifier);
      else void buscar();
    } else if (ev.key === "ArrowDown" && listaAberta) {
      ev.preventDefault();
      setAtivo((i) => (i + 1) % resultados.length);
    } else if (ev.key === "ArrowUp" && listaAberta) {
      ev.preventDefault();
      setAtivo((i) => (i <= 0 ? resultados.length - 1 : i - 1));
    } else if (ev.key === "Escape" && resultados) {
      // Fecha só a lista; sem o preventDefault o browser também limparia o campo de busca.
      ev.preventDefault();
      setResultados(null);
    }
  }

  return (
    <div
      className={styles.search}
      onBlur={(ev) => {
        // Fecha a lista quando o foco sai da busca.
        if (!ev.currentTarget.contains(ev.relatedTarget as Node | null)) setResultados(null);
      }}
    >
      <input
        ref={campo}
        className={styles.input}
        type="search"
        role="combobox"
        aria-label="Search issues"
        aria-autocomplete="none"
        aria-expanded={listaAberta}
        aria-controls={listaId}
        aria-activedescendant={listaAberta && ativo >= 0 ? opcaoId(ativo) : undefined}
        placeholder="Search issues…"
        value={texto}
        onChange={(ev) => {
          // Digitou de novo: a busca anterior não vale mais, nem a lista dela.
          pedido.current?.abort();
          setResultados(null);
          setTexto(ev.target.value);
        }}
        onKeyDown={aoTeclarNoCampo}
      />
      <kbd className={styles.hint} aria-hidden="true">
        /
      </kbd>
      {listaAberta && (
        <ul id={listaId} className={styles.popup} role="listbox" aria-label="Search results">
          {resultados.map((item, i) => (
            <li
              key={item.identifier}
              id={opcaoId(i)}
              className={i === ativo ? `${styles.option} ${styles.active}` : styles.option}
              role="option"
              aria-selected={i === ativo}
              // Mantém o foco no campo para o clique não fechar a lista antes.
              onMouseDown={(ev) => ev.preventDefault()}
              onMouseEnter={() => setAtivo(i)}
              onClick={() => abrir(item.identifier)}
            >
              <span className={styles.identifier}>{item.identifier}</span>
              {" · "}
              <span className={styles.title}>{item.title}</span>
            </li>
          ))}
        </ul>
      )}
      {resultados !== null && resultados.length === 0 && (
        <div className={`${styles.popup} ${styles.empty}`} role="status">
          No issues found
        </div>
      )}
    </div>
  );
}
