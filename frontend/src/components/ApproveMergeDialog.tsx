import { ConfirmDialog } from "./ConfirmDialog";
import styles from "./ApproveMergeDialog.module.css";

type ApproveMergeDialogProps = {
  open: boolean;
  issueRef: string;
  files: string[];
  shaShort: string;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
};

// Confirmação do merge de PR com arquivos sensíveis (Figma 141:3985).
export function ApproveMergeDialog({ open, issueRef, files, shaShort, busy, onConfirm, onCancel }: ApproveMergeDialogProps) {
  return (
    <ConfirmDialog
      open={open}
      title={`Approve merge of ${issueRef}?`}
      description="The review approved this PR, but it changes sensitive files:"
      confirmLabel="Approve merge"
      tone="primary"
      busy={busy}
      onConfirm={onConfirm}
      onCancel={onCancel}
    >
      <ConfirmDialog.MonoList items={files} />
      <p className={styles.note}>
        Merges commit <code className={styles.sha}>{shaShort}</code> with squash.
      </p>
    </ConfirmDialog>
  );
}
