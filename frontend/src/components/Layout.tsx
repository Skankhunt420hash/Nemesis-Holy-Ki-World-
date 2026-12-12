import { useState, type ReactNode } from "react";
import { MODULES } from "../navigation";
import { useAuth } from "../auth/AuthContext";

export function Layout({ route, navigate, children }: { route: string; navigate: (id: string) => void; children: ReactNode }) {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);

  return (
    <div className="shell">
      <aside className={`sidebar ${open ? "open" : ""}`}>
        <div className="brand">
          <img src="/icon.svg" alt="" width={34} height={34} />
          <div>
            <div className="brand-name">NEMESIS</div>
            <div className="brand-sub">HOLY AGENT WORLD</div>
          </div>
        </div>
        <nav aria-label="Main navigation">
          <ul>
            {MODULES.map((m) => (
              <li key={m.id}>
                <button
                  type="button"
                  className={`nav-item ${route === m.id ? "active" : ""} ${m.status}`}
                  aria-current={route === m.id ? "page" : undefined}
                  onClick={() => {
                    navigate(m.id);
                    setOpen(false);
                  }}
                >
                  <span className="glyph" aria-hidden>
                    {m.glyph}
                  </span>
                  <span className="label">{m.label}</span>
                  {m.status === "planned" && <span className="planned-tag">Planned</span>}
                </button>
              </li>
            ))}
          </ul>
        </nav>
        <div className="sidebar-footer">
          {user ? (
            <span>
              {user.username} · <em>{user.role}</em>
            </span>
          ) : (
            <span>Not signed in</span>
          )}
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <button type="button" className="menu-toggle" aria-label="Toggle navigation" onClick={() => setOpen((o) => !o)}>
            ☰
          </button>
          <span className="topbar-title">{MODULES.find((m) => m.id === route)?.label ?? "Not found"}</span>
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  );
}
