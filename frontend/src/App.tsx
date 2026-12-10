import { BrowserRouter, Route, Routes, useParams } from "react-router";
import { AuthProvider } from "./auth/AuthContext";
import { ComponentGallery } from "./components/ComponentGallery";
import { ToastProvider } from "./components/Toast";
import { AppLayout } from "./shell/AppLayout";
import { EmptyPage } from "./shell/EmptyPage";
import { PAGES } from "./shell/pages";

// Detalhe da execução: por enquanto só mostra a referência da issue.
function ExecutionPage() {
  const { ref = "" } = useParams();
  return <EmptyPage title={ref} />;
}

// Rotas separadas do roteador para os testes usarem MemoryRouter.
export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<EmptyPage title={PAGES.overview.label} />} />
        <Route path={PAGES.executions.path} element={<EmptyPage title={PAGES.executions.label} />} />
        <Route path={`${PAGES.executions.path}/:ref`} element={<ExecutionPage />} />
        <Route path={PAGES.projects.path} element={<EmptyPage title={PAGES.projects.label} />} />
        <Route path={PAGES.usage.path} element={<EmptyPage title={PAGES.usage.label} />} />
        <Route path={PAGES.settings.path} element={<EmptyPage title={PAGES.settings.label} />} />
        <Route path="components" element={<ComponentGallery />} />
        <Route path="*" element={<EmptyPage title="Not found" />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </ToastProvider>
    </AuthProvider>
  );
}
