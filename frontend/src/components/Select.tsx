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

// Select "somente escolha" (APG select-only combobox): o foco fica no botão e a opção
// ativa é apontada por aria-activedescendant. A primeira opção é sempre `allLabel` (null).
export function Select({ label, allLabel, options, value, onChange }: SelectProps) {
  const base = useId();
  const raiz = useRef<HTMLDivElement>(null);
  const botao = useRef<HTMLButtonElement>(null);
  const [aberto, setAberto] = useState(false);
  const [ativo, setAtivo] = useState(0);

  const itens: { value: string | null; label: string }[] = [{ value: null, label: allLabel }, ...options];
  const selecionado = value === null ? 0 : itens.findIndex((o) => o.value === value);
  // Valor fora das opções (ex.: URL compartilhada): mostra o valor cru, sem opção selecionada.
  const textoValor = value === null ? allLabel : (itens[selecionado]?.label ?? value);
  const idOpcao = (i: number) => `${base}-opcao-${i}`;

  function abrir() {
    setAtivo(Math.max(selecionado, 0));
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
        setAtivo((i) => Math.min(i + 1, itens.length - 1));
        break;
      case "ArrowUp":
        ev.preventDefault();
        setAtivo((i) => Math.max(i - 1, 0));
        break;
      case "Home":
        ev.preventDefault();
        setAtivo(0);
        break;
      case "End":
        ev.preventDefault();
        setAtivo(itens.length - 1);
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
        <ul id={`${base}-lista`} role="listbox" aria-labelledby={`${base}-rotulo`} className={styles.list}>
          {itens.map((o, i) => (
            <li
              key={o.value ?? "__all"}
              id={idOpcao(i)}
              role="option"
              aria-selected={i === selecionado}
              data-active={i === ativo || undefined}
              className={styles.option}
              // Mantém o foco no botão ao clicar na opção.
              onMouseDown={(ev) => ev.preventDefault()}
              onMouseEnter={() => setAtivo(i)}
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
