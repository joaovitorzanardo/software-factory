import { useParams } from "react-router";
import { EmptyPage } from "../../shell/EmptyPage";

// Detalhe da execução: por enquanto só mostra a referência da issue.
export function ExecutionDetailPage() {
  const { ref = "" } = useParams();
  return <EmptyPage title={ref} />;
}
