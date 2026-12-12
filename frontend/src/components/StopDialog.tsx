import { ConfirmDialog } from "./ConfirmDialog";

type StopDialogProps = {
  open: boolean;
  issueRef: string;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
};

// Confirmação do Stop (Figma 141:3619).
export function StopDialog({ open, issueRef, busy, onConfirm, onCancel }: StopDialogProps) {
  return (
    <ConfirmDialog
      open={open}
      title={`Stop ${issueRef}?`}
      description="Pauses the run and moves the issue to Paused. The branch and any open PR stay. Move it back to To Do to resume."
      confirmLabel="Stop"
      tone="danger"
      busy={busy}
      onConfirm={onConfirm}
      onCancel={onCancel}
    />
  );
}
