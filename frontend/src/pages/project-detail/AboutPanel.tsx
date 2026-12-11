import type { ReactNode } from "react";
import { Card } from "./Card";
import { linkText } from "./format";
import styles from "./AboutPanel.module.css";
import type { About } from "./types";

function Link({ href, children }: { href: string; children: string }) {
  return (
    <a className={styles.link} href={href} target="_blank" rel="noopener noreferrer">
      {`${children}  ↗`}
    </a>
  );
}

function Fato({ rotulo, children }: { rotulo: string; children: ReactNode }) {
  return (
    <div className={styles.fato}>
      <dt className={styles.rotulo}>{rotulo}</dt>
      <dd className={styles.valor}>{children}</dd>
    </div>
  );
}

// Painel "About" (Figma 117:5262): descrição e quatro fatos; valor ausente vira "—".
export function AboutPanel({ about, name, prefix }: { about: About; name: string; prefix: string | null }) {
  const linear = about.links.linear;
  const repo = about.links.repo;
  return (
    <Card title="About">
      <div className={styles.corpo}>
        {about.description ? <p className={styles.descricao}>{about.description}</p> : null}
        <dl className={styles.fatos}>
          <Fato rotulo="Linear">
            {linear ? <Link href={linear}>{prefix ? `${name} · ${prefix}` : name}</Link> : "—"}
          </Fato>
          <Fato rotulo="Repository">{repo ? <Link href={repo}>{linkText(repo)}</Link> : "—"}</Fato>
          <Fato rotulo="Test command">
            {about.test_command ? <span className={styles.mono}>{about.test_command}</span> : "—"}
          </Fato>
          <Fato rotulo="Labels that trigger">{about.labels.length > 0 ? about.labels.join(", ") : "—"}</Fato>
        </dl>
      </div>
    </Card>
  );
}
