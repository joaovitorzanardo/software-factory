import { Fragment } from "react";
import { useLocation } from "react-router";
import type { HeaderResponse } from "../api/types";
import { breadcrumb } from "./breadcrumb";
import styles from "./Header.module.css";
import { SearchBox } from "./SearchBox";
import { UsageMeter } from "./UsageMeter";

// Header da casca: trilha, medidor da janela de 5 h, busca, Help e Account (só visuais).
export function Header({ header }: { header: HeaderResponse | null }) {
  const trilha = breadcrumb(useLocation().pathname);
  return (
    <header className={styles.header}>
      <nav className={styles.breadcrumb} aria-label="Breadcrumb">
        <ol className={styles.crumbs}>
          {trilha.map((segmento, i) => {
            const atual = i === trilha.length - 1;
            return (
              <Fragment key={`${i}-${segmento}`}>
                {i > 0 && (
                  <>
                    {" "}
                    <li className={styles.separator} aria-hidden="true">
                      /
                    </li>{" "}
                  </>
                )}
                <li className={atual ? styles.current : styles.crumb} aria-current={atual ? "page" : undefined}>
                  {segmento}
                </li>
              </Fragment>
            );
          })}
        </ol>
      </nav>
      <UsageMeter window={header?.window ?? null} />
      <SearchBox />
      <span className={styles.help}>Help</span>
      <span className={styles.account}>
        <span className={styles.avatar} aria-hidden="true">
          E
        </span>
        <span className={styles.accountLabel}>Account</span>
      </span>
    </header>
  );
}
