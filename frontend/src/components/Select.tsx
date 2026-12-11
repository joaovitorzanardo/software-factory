import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import styles from "./Select.module.css";
import { useDismiss } from "./useDismiss";

export type SelectOption = { value: string; label: string; disabled?: boolean };

type SelectProps = {
  label: string;
  // Sem allLabel não há a opção "todas" (null); na variante filter ele é obrigatório por convenção.
  allLabel?: string;
  variant?: "filter" | "field";
  disabled?: boolean;
  options: SelectOption[];
  value: string | null;
  onChange: (value: string | null) => void;
};

const TODAS = "__all";

// Select "somente escolha" (APG select-only combobox): o foco fica no botão e a opção
// ativa é apontada por aria-activedescendant. A primeira opção é sempre `allLabel` (null).
export function Select({ label, allLabel, variant = "filter", disabled = false, options, value, onChange }: SelectProps) {
  const base = useId();
  const raiz = useRef<HTMLDivElement>(null);
  const botao = useRef<HTMLButtonElement>(null);
  const [aberto, setAberto] = useState(false);
  // A opção ativa é guardada pela chave (valor), não pelo índice: se as opções mudarem
  // com a lista aberta, cai na primeira em vez de apontar para algo que não existe.
  const [chaveAtiva, setChaveAtiva] = useState(TODAS);

  const itens: { value: string | null; label: string; disabled?: boolean }[] =
    allLabel === undefined ? options : [{ value: null, label: allLabel }, ...options];
  // Sem opção "todas", value null não seleciona nada.
  const selecionado = value === null ? (allLabel === undefined ? -1 : 0) : itens.findIndex((o) => o.value === value);
  // Valor fora das opções (ex.: URL compartilhada): mostra o valor cru, sem opção selecionada.
  const textoValor = value === null ? (allLabel ?? "") : (itens[selecionado]?.label ?? value);
  const chaveDe = (i: number) => itens[i].value ?? TODAS;
  const ativo = Math.max(
    itens.findIndex((o) => (o.value ?? TODAS) === chaveAtiva),
    0,
  );
  const idOpcao = (i: number) => `${base}-opcao-${i}`;

  // Próximo índice habilitado na direção dada (-1/+1) a partir de `de`; se não houver, fica em `de`.
  function vizinho(de: number, passo: 1 | -1) {
    for (let i = de + passo; i >= 0 && i < itens.length; i += passo) if (!itens[i].disabled) return i;
    return de;
  }
  const primeiro = () => (itens[0]?.disabled ? vizinho(0, 1) : 0);
  const ultimo = () => (itens[itens.length - 1]?.disabled ? vizinho(itens.length - 1, -1) : itens.length - 1);

  function abrir() {
    if (disabled || itens.length === 0) return;
    setChaveAtiva(chaveDe(selecionado >= 0 && !itens[selecionado].disabled ? selecionado : primeiro()));
    setAberto(true);
  }

  function fechar(devolverFoco: boolean) {
    setAberto(false);
    if (devolverFoco) botao.current?.focus();
  }

  function escolher(i: number) {
    if (itens[i].disabled) return;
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
        setChaveAtiva(chaveDe(vizinho(ativo, 1)));
        break;
      case "ArrowUp":
        ev.preventDefault();
        setChaveAtiva(chaveDe(vizinho(ativo, -1)));
        break;
      case "Home":
        ev.preventDefault();
        setChaveAtiva(chaveDe(primeiro()));
        break;
      case "End":
        ev.preventDefault();
        setChaveAtiva(chaveDe(ultimo()));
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
    <div ref={raiz} className={styles.select} data-variant={variant}>
      {variant === "field" && (
        <span id={`${base}-rotulo`} className={styles.fieldLabel}>
          {label}
        </span>
      )}
      <button
        ref={botao}
        type="button"
        role="combobox"
        className={styles.box}
        aria-haspopup="listbox"
        disabled={disabled}
        aria-expanded={aberto}
        aria-controls={`${base}-lista`}
        aria-labelledby={`${base}-rotulo ${base}-valor`}
        aria-activedescendant={aberto ? idOpcao(ativo) : undefined}
        onClick={() => (aberto ? fechar(false) : abrir())}
        onKeyDown={aoTeclar}
        onKeyUp={aoSoltar}
        onBlur={() => setAberto(false)}
      >
        {variant === "filter" && (
          <span id={`${base}-rotulo`} className={styles.label}>
            {label}
          </span>
        )}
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
              aria-disabled={o.disabled || undefined}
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
