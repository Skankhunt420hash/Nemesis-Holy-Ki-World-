import { AuthProvider } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { Panel } from "./components/ui";
import { findModule } from "./navigation";
import { useHashRoute } from "./useHashRoute";
import { Agents } from "./views/Agents";
import { CommandCenter } from "./views/CommandCenter";
import { GenesisLab } from "./views/GenesisLab";
import { RequireAuth } from "./views/Login";
import { Multiverse } from "./views/Multiverse";
import { Planned } from "./views/Planned";
import { Settings } from "./views/Settings";
import { WorldBuilder } from "./views/WorldBuilder";

function View({ route }: { route: string }) {
  const module = findModule(route);
  if (!module) return <Panel title="Not found">Unknown module.</Panel>;
  if (module.status === "planned") return <Planned module={module} />;
  switch (module.id) {
    case "command-center":
      return <CommandCenter />;
    case "multiverse":
      return (
        <RequireAuth>
          <Multiverse />
        </RequireAuth>
      );
    case "world-builder":
      return (
        <RequireAuth>
          <WorldBuilder />
        </RequireAuth>
      );
    case "agents":
      return (
        <RequireAuth>
          <Agents />
        </RequireAuth>
      );
    case "laboratory":
      return (
        <RequireAuth>
          <GenesisLab />
        </RequireAuth>
      );
    case "settings":
      return (
        <RequireAuth>
          <Settings />
        </RequireAuth>
      );
    default:
      return <Planned module={module} />;
  }
}

export function App() {
  const [route, navigate] = useHashRoute();
  return (
    <AuthProvider>
      <Layout route={route} navigate={navigate}>
        <View route={route} />
      </Layout>
    </AuthProvider>
  );
}
