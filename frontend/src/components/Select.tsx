import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import styles from "./Select.module.css";
import { useDismiss } from "./useDismiss";

export type SelectOption = { value: string; label: string };

type SelectProps = {
  label: string;
  allLabel: string;
  options: SelectOption[];
  value: string | null;
  onChange: (value: string | null) => void;
};

const TODAS = "__all";

// Select "somente escolha" (APG select-only combobox): o foco fica no botão e a opção
// ativa é apontada por aria-activedescendant. A primeira opção é sempre `allLabel` (null).
export function Select({ label, allLabel, options, value, onChange }: SelectProps) {
  const base = useId();
  const raiz = useRef<HTMLDivElement>(null);
  const botao = useRef<HTMLButtonElement>(null);
  const [aberto, setAberto] = useState(false);
  // A opção ativa é guardada pela chave (valor), não pelo índice: se as opções mudarem
  // com a lista aberta, cai na primeira em vez de apontar para algo que não existe.
  const [chaveAtiva, setChaveAtiva] = useState(TODAS);

  const itens: { value: string | null; label: string }[] = [{ value: null, label: allLabel }, ...options];
  const selecionado = value === null ? 0 : itens.findIndex((o) => o.value === value);
  // Valor fora das opções (ex.: URL compartilhada): mostra o valor cru, sem opção selecionada.
  const textoValor = value === null ? allLabel : (itens[selecionado]?.label ?? value);
  const chaveDe = (i: number) => itens[i].value ?? TODAS;
  const ativo = Math.max(
    itens.findIndex((o) => (o.value ?? TODAS) === chaveAtiva),
    0,
  );
  const idOpcao = (i: number) => `${base}-opcao-${i}`;

  function abrir() {
    setChaveAtiva(chaveDe(Math.max(selecionado, 0)));
    setAberto(true);
  }

  function fechar(devolverFoco: boolean) {
    setAberto(false);
    if (devolverFoco) botao.current?.focus();
  }

  function escolher(i: number) {
    onChange(itens[i].value);
    fechar(true);
  }

  useDismiss(aberto, [raiz], () => fechar(false));

  // A opção ativa acompanha a rolagem da lista (jsdom não tem scrollIntoView).
  useEffect(() => {
    if (!aberto) return;
    const el = document.getElementById(`${base}-opcao-${ativo}`);
    el?.scrollIntoView?.({ block: "nearest" });
  }, [aberto, ativo, base]);

  function aoTeclar(ev: KeyboardEvent<HTMLButtonElement>) {
    if (!aberto) {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(ev.key)) {
        ev.preventDefault();
        abrir();
      }
      return;
    }
    switch (ev.key) {
      case "ArrowDown":
        ev.preventDefault();
        setChaveAtiva(chaveDe(Math.min(ativo + 1, itens.length - 1)));
        break;
      case "ArrowUp":
        ev.preventDefault();
        setChaveAtiva(chaveDe(Math.max(ativo - 1, 0)));
        break;
      case "Home":
        ev.preventDefault();
        setChaveAtiva(chaveDe(0));
        break;
      case "End":
        ev.preventDefault();
        setChaveAtiva(chaveDe(itens.length - 1));
        break;
      case "Enter":
      case " ":
        ev.preventDefault();
        escolher(ativo);
        break;
      case "Escape":
        // O useDismiss também ouve o Esc, mas só ele devolve o foco aqui.
        ev.preventDefault();
        fechar(true);
        break;
    }
  }

  // Firefox dispara o click no keyup do Espaço mesmo com o keydown cancelado.
  function aoSoltar(ev: KeyboardEvent<HTMLButtonElement>) {
    if (ev.key === " ") ev.preventDefault();
  }

  return (
    <div ref={raiz} className={styles.select}>
      <button
        ref={botao}
        type="button"
        role="combobox"
        className={styles.box}
        aria-haspopup="listbox"
        aria-expanded={aberto}
        aria-controls={`${base}-lista`}
        aria-labelledby={`${base}-rotulo ${base}-valor`}
        aria-activedescendant={aberto ? idOpcao(ativo) : undefined}
        onClick={() => (aberto ? fechar(false) : abrir())}
        onKeyDown={aoTeclar}
        onKeyUp={aoSoltar}
        onBlur={() => setAberto(false)}
      >
        <span id={`${base}-rotulo`} className={styles.label}>
          {label}
        </span>
        <span id={`${base}-valor`} className={styles.value}>
          {textoValor}
        </span>
        <span className={styles.chevron} aria-hidden="true" />
      </button>
      {aberto && (
        <ul id={`${base}-lista`} role="listbox" aria-labelledby={`${base}-rotulo`} className={styles.list}
          // Mantém o foco no botão ao clicar na opção, no padding ou na barra de rolagem.
          onMouseDown={(ev) => ev.preventDefault()}
        >
          {itens.map((o, i) => (
            <li
              key={o.value ?? TODAS}
              id={idOpcao(i)}
              role="option"
              aria-selected={i === selecionado}
              data-active={i === ativo || undefined}
              className={styles.option}
              onMouseEnter={() => setChaveAtiva(chaveDe(i))}
              onClick={() => escolher(i)}
            >
              {o.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
