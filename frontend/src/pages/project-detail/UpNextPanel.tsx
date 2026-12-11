import { StatusPill } from "../../components/StatusPill";
import { Card } from "./Card";
import { upNextMeta, upNextSubtitle } from "./format";
import styles from "./UpNextPanel.module.css";
import type { UpNext, UpNextItem } from "./types";

const MENSAGENS = {
  not_configured: "Linear isn't connected, so the To Do queue can't be shown.",
  unavailable: "Couldn't reach Linear. Trying again shortly.",
} as const;

function Linha({ item, posicao }: { item: UpNextItem; posicao: number }) {
  const conteudo = (
    <>
      <span className={styles.posicao}>{posicao}</span>
      <span className={styles.chave}>{item.identifier}</span>
      <span className={styles.texto}>
        <span className={styles.titulo}>{item.title}</span>
        <span className={styles.meta}>{upNextMeta(item)}</span>
      </span>
      <StatusPill state="queued" />
    </>
  );
  return (
    <li className={styles.item}>
      {item.url ? (
        <a className={styles.linha} href={item.url} target="_blank" rel="noopener noreferrer">
          {conteudo}
        </a>
      ) : (
        <div className={styles.linha}>{conteudo}</div>
      )}
    </li>
  );
}

// Painel "Up next" (Figma 117:5250): fila do To Do no Linear.
export function UpNextPanel({ upNext, linearUrl }: { upNext: UpNext; linearUrl: string | null }) {
  const subtitulo = upNext.available && upNext.items.length > 0 ? upNextSubtitle(upNext.items.length, upNext.total) : undefined;
  const acao = linearUrl ? (
    <a className={styles.verTodas} href={linearUrl} target="_blank" rel="noopener noreferrer">
      {"View all in Linear  ↗"}
    </a>
  ) : null;

  let corpo;
  if (!upNext.available) {
    corpo = <p className={styles.vazio}>{upNext.reason ? MENSAGENS[upNext.reason] : MENSAGENS.unavailable}</p>;
  } else if (upNext.items.length === 0) {
    corpo = <p className={styles.vazio}>No issues in To Do</p>;
  } else {
    corpo = (
      <ol className={styles.lista}>
        {upNext.items.map((item, i) => (
          <Linha key={item.identifier} item={item} posicao={i + 1} />
        ))}
      </ol>
    );
  }

  return (
    <Card title="Up next" subtitle={subtitulo} action={acao}>
      {corpo}
    </Card>
  );
}
