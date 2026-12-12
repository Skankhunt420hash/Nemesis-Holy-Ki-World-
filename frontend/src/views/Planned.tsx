import type { NavModule } from "../navigation";
import { Badge, Panel } from "../components/ui";

export function Planned({ module }: { module: NavModule }) {
  return (
    <Panel title={<>{module.label} <Badge tone="violet">Planned · Phase {module.phase}</Badge></>} className="planned-panel">
      <p>{module.summary}</p>
      <p className="hint">This module is not implemented yet. No interactions are available, and nothing here is simulated.</p>
    </Panel>
  );
}
