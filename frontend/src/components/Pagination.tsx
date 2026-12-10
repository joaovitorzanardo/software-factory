import styles from "./Pagination.module.css";

// Primeira, última e uma janela de 3 páginas em volta da atual (presa às bordas).
// Todo salto vira "gap". Atual além do fim é presa à última página.
export function pageItems(current: number, totalPages: number): (number | "gap")[] {
  if (totalPages < 1) return [];
  const atual = Math.min(Math.max(current, 1), totalPages);
  const inicio = Math.max(1, Math.min(atual - 1, totalPages - 2));
  const fim = Math.min(totalPages, inicio + 2);
  const paginas = new Set([1, totalPages]);
  for (let p = inicio; p <= fim; p++) paginas.add(p);
  const itens: (number | "gap")[] = [];
  let anterior = 0;
  for (const p of [...paginas].sort((a, b) => a - b)) {
    if (anterior && p - anterior > 1) itens.push("gap");
    itens.push(p);
    anterior = p;
  }
  return itens;
}

type PaginationProps = {
  page: number;
  pageSize: number;
  total: number;
  noun?: string;
  onPageChange: (page: number) => void;
};

// Paginação (Figma 197:4936): texto do intervalo e controles de página.
export function Pagination({ page, pageSize, total, noun = "issues", onPageChange }: PaginationProps) {
  if (total <= 0) return null;
  const totalPages = Math.ceil(total / pageSize);
  const inicio = (page - 1) * pageSize + 1;
  const texto =
    inicio > total ? `Showing 0 of ${total} ${noun}` : `Showing ${inicio}–${Math.min(page * pageSize, total)} of ${total} ${noun}`;
  return (
    <nav className={styles.pagination} aria-label="Pagination">
      <p className={styles.text}>{texto}</p>
      <button
        type="button"
        className={styles.item}
        aria-label="Previous page"
        disabled={page <= 1}
        onClick={() => onPageChange(Math.min(page - 1, totalPages))}
      >
        ‹
      </button>
      {pageItems(page, totalPages).map((item, i) =>
        item === "gap" ? (
          <span key={`gap-${i}`} className={styles.gap}>
            …
          </span>
        ) : (
          <button
            key={item}
            type="button"
            className={styles.item}
            aria-current={item === page ? "page" : undefined}
            onClick={() => onPageChange(item)}
          >
            {item}
          </button>
        ),
      )}
      <button
        type="button"
        className={styles.item}
        aria-label="Next page"
        disabled={page >= totalPages}
        onClick={() => onPageChange(page + 1)}
      >
        ›
      </button>
    </nav>
  );
}
