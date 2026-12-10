import { Outlet } from "react-router";
import { AuthNotice } from "../auth/AuthNotice";
import styles from "./AppLayout.module.css";
import { Sidebar } from "./Sidebar";
import { useShellData } from "./useShellData";

// Sidebar fixa à esquerda; à direita, header, aviso de login e a página da rota.
export function AppLayout() {
  const { header, health } = useShellData();
  return (
    <div className={styles.shell}>
      <Sidebar header={header} health={health} />
      <div className={styles.column}>
        {/* Lugar do header da Task 5. */}
        <header className={styles.header} />
        <main className={styles.content}>
          <AuthNotice />
          <Outlet />
        </main>
      </div>
    </div>
  );
}
