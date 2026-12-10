import { BrowserRouter, Route, Routes } from "react-router";
import { AuthProvider } from "./auth/AuthContext";
import { ComponentGallery } from "./components/ComponentGallery";
import { ToastProvider } from "./components/Toast";
import { AppLayout } from "./shell/AppLayout";
import { EmptyPage } from "./shell/EmptyPage";
import { PAGES } from "./shell/pages";
import { ExecutionDetailPage } from "./pages/execution-detail/ExecutionDetailPage";
import { ExecutionsPage } from "./pages/executions/ExecutionsPage";
import { OverviewPage } from "./pages/overview/OverviewPage";
import { ProjectDetailPage } from "./pages/project-detail/ProjectDetailPage";
import { ProjectsPage } from "./pages/projects/ProjectsPage";
import { SettingsPage } from "./pages/settings/SettingsPage";
import { UsagePage } from "./pages/usage/UsagePage";

// Rotas separadas do roteador para os testes usarem MemoryRouter.
export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<OverviewPage />} />
        <Route path={PAGES.executions.path} element={<ExecutionsPage />} />
        <Route path={`${PAGES.executions.path}/:ref`} element={<ExecutionDetailPage />} />
        <Route path={PAGES.projects.path} element={<ProjectsPage />} />
        <Route path={`${PAGES.projects.path}/:id`} element={<ProjectDetailPage />} />
        <Route path={PAGES.usage.path} element={<UsagePage />} />
        <Route path={PAGES.settings.path} element={<SettingsPage />} />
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
