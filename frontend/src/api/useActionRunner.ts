import { useCallback, useRef, useState } from "react";
import { useToast } from "../components/Toast";
import { ApiError, UnauthorizedError } from "./client";

export type ActionSpec = {
  send: () => Promise<unknown>;
  saved: string;
  failed: string;
  onSuccess?: () => void;
  onConflict?: () => void; // 409
};

// Executa uma ação de escrita: barra envio duplo, mostra Saved/Error (com Retry) e trata 409/401.
export function useActionRunner(): { busy: boolean; run: (spec: ActionSpec) => Promise<boolean> } {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  // O ref barra o clique duplo no mesmo tick, antes de o estado renderizar.
  const busyRef = useRef(false);

  const run = useCallback(
    async (spec: ActionSpec): Promise<boolean> => {
      if (busyRef.current) return false;
      busyRef.current = true;
      setBusy(true);
      try {
        await spec.send();
        spec.onSuccess?.();
        toast.show({ kind: "saved", message: spec.saved });
        return true;
      } catch (err) {
        // 401: o AuthProvider já leva ao login; toast seria ruído.
        if (err instanceof UnauthorizedError) return false;
        if (err instanceof ApiError && err.status === 409) spec.onConflict?.();
        toast.show({
          kind: "error",
          message: spec.failed,
          action: { label: "Retry", onClick: () => void run(spec) },
        });
        return false;
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    },
    [toast],
  );

  return { busy, run };
}
