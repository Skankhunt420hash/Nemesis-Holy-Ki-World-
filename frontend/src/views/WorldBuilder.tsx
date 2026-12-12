import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api/client";
import { ATMOSPHERES, CLIMATES, TERRAINS, WORLD_STATUSES, type World, type WorldConfig } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, ErrorNote, Panel, ShortId } from "../components/ui";
import { useAsync } from "../useAsync";

const NUMERIC: { key: keyof WorldConfig; label: string; step: string; min: number; max: number }[] = [
  { key: "seed", label: "Seed", step: "1", min: 0, max: Number.MAX_SAFE_INTEGER },
  { key: "gravity", label: "Gravity (m/s²)", step: "0.01", min: 0, max: 500 },
  { key: "day_length_hours", label: "Day length (h)", step: "0.1", min: 0.1, max: 10000 },
  { key: "time_scale", label: "Time scale ×", step: "0.1", min: 0, max: 10000 },
  { key: "technology_level", label: "Technology level", step: "1", min: 0, max: 100 },
  { key: "max_population", label: "Max population", step: "1", min: 0, max: 10000000 },
];

function ConfigFields({ config, onChange, disabled }: { config: WorldConfig; onChange: (c: WorldConfig) => void; disabled?: boolean }) {
  const set = <K extends keyof WorldConfig>(key: K, value: WorldConfig[K]) => onChange({ ...config, [key]: value });
  return (
    <div className="config-grid">
      {NUMERIC.map((f) => (
        <label key={f.key}>
          {f.label}
          <input
            type="number"
            step={f.step}
            min={f.min}
            max={f.max}
            disabled={disabled}
            value={config[f.key] as number}
            onChange={(e) => set(f.key, Number(e.target.value) as never)}
            required
          />
        </label>
      ))}
      <label>
        Climate
        <select disabled={disabled} value={config.climate} onChange={(e) => set("climate", e.target.value as WorldConfig["climate"])}>
          {CLIMATES.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
      </label>
      <label>
        Terrain
        <select disabled={disabled} value={config.terrain} onChange={(e) => set("terrain", e.target.value as WorldConfig["terrain"])}>
          {TERRAINS.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
      </label>
      <label>
        Atmosphere
        <select
          disabled={disabled}
          value={config.atmosphere}
          onChange={(e) => set("atmosphere", e.target.value as WorldConfig["atmosphere"])}
        >
          {ATMOSPHERES.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
      </label>
    </div>
  );
}

const DEFAULT_CONFIG: WorldConfig = {
  seed: 0,
  gravity: 9.81,
  day_length_hours: 24,
  time_scale: 1,
  climate: "temperate",
  terrain: "continental",
  atmosphere: "breathable",
  technology_level: 0,
  max_population: 1000,
};

function CreateWorld({ onCreated }: { onCreated: (w: World) => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [designation, setDesignation] = useState("");
  const [config, setConfig] = useState<WorldConfig>(DEFAULT_CONFIG);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      const world = await api.createWorld({
        name,
        description,
        config,
        primary_dimension: designation ? { designation: designation.toUpperCase() } : {},
      });
      setName("");
      setDescription("");
      setDesignation("");
      setConfig(DEFAULT_CONFIG);
      onCreated(world);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title="Create world">
      <form className="form" onSubmit={submit}>
        <label>
          Name
          <input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} required />
        </label>
        <label>
          Description
          <textarea value={description} maxLength={5000} onChange={(e) => setDescription(e.target.value)} rows={2} />
        </label>
        <label>
          Primary dimension designation <span className="hint">(optional, e.g. C-137)</span>
          <input value={designation} pattern="[A-Za-z0-9][A-Za-z0-9\-]{0,39}" onChange={(e) => setDesignation(e.target.value)} />
        </label>
        <ConfigFields config={config} onChange={setConfig} />
        {error && (
          <p className="error-note" role="alert">
            {error}
          </p>
        )}
        <button className="btn primary" disabled={busy}>
          {busy ? "Creating…" : "Create world"}
        </button>
      </form>
    </Panel>
  );
}

function EditWorld({ world, onSaved, canWrite }: { world: World; onSaved: (w: World) => void; canWrite: boolean }) {
  const [name, setName] = useState(world.name);
  const [status, setStatus] = useState(world.status);
  const [config, setConfig] = useState(world.config);
  const [message, setMessage] = useState<string>();
  const [error, setError] = useState<string>();

  useEffect(() => {
    setName(world.name);
    setStatus(world.status);
    setConfig(world.config);
  }, [world]);

  useEffect(() => {
    setMessage(undefined);
    setError(undefined);
  }, [world.id]);

  async function save(e: FormEvent) {
    e.preventDefault();
    setError(undefined);
    try {
      const updated = await api.updateWorld(world.id, { name, status, config, expected_version: world.version });
      setMessage(updated.version === world.version ? "No changes." : `Saved — version ${updated.version}.`);
      onSaved(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    }
  }

  const dim = world.dimensions.find((d) => d.is_primary);
  return (
    <Panel title={<>Configure · {world.name} {world.is_dev_fixture && <Badge tone="warn">Dev fixture</Badge>}</>}>
      <dl className="meta">
        <dt>ID</dt>
        <dd>
          <ShortId id={world.id} />
        </dd>
        <dt>Version</dt>
        <dd>{world.version}</dd>
        {dim && (
          <>
            <dt>Primary dimension</dt>
            <dd>
              {dim.designation} · ({dim.coordinates.x}, {dim.coordinates.y}, {dim.coordinates.z}, {dim.coordinates.w})
            </dd>
          </>
        )}
      </dl>
      <form className="form" onSubmit={save}>
        <label>
          Name
          <input value={name} disabled={!canWrite} maxLength={120} onChange={(e) => setName(e.target.value)} required />
        </label>
        <label>
          Status
          <select value={status} disabled={!canWrite} onChange={(e) => setStatus(e.target.value as World["status"])}>
            {WORLD_STATUSES.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <ConfigFields config={config} onChange={setConfig} disabled={!canWrite} />
        {error && (
          <p className="error-note" role="alert">
            {error}
          </p>
        )}
        {message && <p className="ok-note">{message}</p>}
        {canWrite && <button className="btn primary">Save configuration</button>}
      </form>
      <p className="hint">These parameters are stored and versioned. No simulation consumes them yet.</p>
    </Panel>
  );
}

export function WorldBuilder() {
  const { can } = useAuth();
  const worlds = useAsync(() => api.listWorlds());
  const [selectedId, setSelectedId] = useState<string>("");
  const selected = useAsync(() => (selectedId ? api.getWorld(selectedId) : Promise.resolve(undefined)), [selectedId]);

  return (
    <div className="grid">
      {can("worlds:write") && (
        <CreateWorld
          onCreated={(w) => {
            worlds.reload();
            setSelectedId(w.id);
          }}
        />
      )}
      <Panel title="Select world">
        <ErrorNote error={worlds.error} />
        <select aria-label="World" value={selectedId} onChange={(e) => setSelectedId(e.target.value)}>
          <option value="">Select a world…</option>
          {worlds.data?.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
              {w.is_dev_fixture ? " [dev fixture]" : ""}
            </option>
          ))}
        </select>
        <ErrorNote error={selected.error} />
        {selected.data && (
          <EditWorld
            world={selected.data}
            canWrite={can("worlds:write")}
            onSaved={() => {
              selected.reload();
              worlds.reload();
            }}
          />
        )}
      </Panel>
    </div>
  );
}
