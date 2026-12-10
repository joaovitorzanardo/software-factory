import { useParams } from "react-router";
import { EmptyPage } from "../../shell/EmptyPage";

// Detalhe do projeto: por enquanto só mostra o id.
export function ProjectDetailPage() {
  const { id = "" } = useParams();
  return <EmptyPage title={id} />;
}
