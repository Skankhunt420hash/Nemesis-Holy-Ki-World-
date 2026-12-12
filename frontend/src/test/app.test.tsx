import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { MODULES } from "../navigation";

function routeFetch(routes: Record<string, unknown>) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = String(input);
    const key = Object.keys(routes).find((k) => url.startsWith(k));
    if (!key) return new Response(JSON.stringify({ error: { code: "not_found", message: "nf" } }), { status: 404 });
    return new Response(JSON.stringify(routes[key]), { status: 200 });
  });
}

const PUBLIC = {
  "/api/v1/system/health": { status: "ok" },
  "/api/v1/system/ready": {
    status: "ready",
    checks: { database: { ok: true }, migrations: { ok: true, revision: "0001_initial", expected: "0001_initial" } },
  },
  "/api/v1/system/version": { name: "NEMESIS", version: "0.1.0", phase: "01", phase_name: "Foundation & Core Architecture" },
};

describe("navigation", () => {
  it("contains all ten main modules", () => {
    expect(MODULES.map((m) => m.label)).toEqual([
      "Command Center",
      "Agents",
      "Companies",
      "Products",
      "Genesis Laboratory",
      "Multiverse",
      "World Builder",
      "NEMESIS Social",
      "GOD Mode",
      "System Settings",
    ]);
  });

  it("marks unimplemented modules as planned", async () => {
    routeFetch(PUBLIC);
    render(<App />);
    const nav = screen.getByRole("navigation", { name: "Main navigation" });
    for (const label of ["Companies", "Products", "Genesis Laboratory", "NEMESIS Social", "GOD Mode"]) {
      const item = within(nav).getByText(label).closest("button")!;
      expect(within(item).getByText("Planned")).toBeTruthy();
    }
    expect(within(within(nav).getByText("World Builder").closest("button")!).queryByText("Planned")).toBeNull();
  });

  it("planned module views offer no interactions", async () => {
    routeFetch(PUBLIC);
    window.location.hash = "/god-mode";
    render(<App />);
    expect(await screen.findByText(/not implemented yet/i)).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});

describe("command center", () => {
  it("shows real backend status from the API", async () => {
    routeFetch(PUBLIC);
    render(<App />);
    expect(await screen.findByText("Connected")).toBeTruthy();
    expect(await screen.findByText("Ready")).toBeTruthy();
    expect(await screen.findByText("v0.1.0")).toBeTruthy();
    expect(await screen.findByText("0001_initial")).toBeTruthy();
    expect(screen.getByText("Authentication required")).toBeTruthy();
  });

  it("shows unreachable when the backend is down", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("down"));
    render(<App />);
    expect(await screen.findByText("Unreachable")).toBeTruthy();
  });
});

describe("protected views", () => {
  it("require sign in", async () => {
    routeFetch(PUBLIC);
    window.location.hash = "/world-builder";
    render(<App />);
    expect(await screen.findByText("Authentication required")).toBeTruthy();
  });

  it("list worlds with dev fixture label when signed in", async () => {
    sessionStorage.setItem("nemesis.session", "tok");
    routeFetch({
      ...PUBLIC,
      "/api/v1/auth/me": {
        user: { id: "u1", username: "elij", email: null, role: "owner", is_active: true, created_at: "", last_login_at: null },
        permissions: ["worlds:read", "portals:read", "portals:write"],
      },
      "/api/v1/worlds": [
        {
          id: "4b456848-b301-41ca-aebd-021127e21cdd",
          slug: "genesis-c-63",
          name: "GENESIS C-63",
          status: "draft",
          is_dev_fixture: true,
          version: 1,
          created_at: "",
          updated_at: "",
        },
      ],
      "/api/v1/portals": [],
    });
    window.location.hash = "/multiverse";
    render(<App />);
    expect(await screen.findByText("genesis-c-63")).toBeTruthy();
    expect(screen.getByText("Dev fixture")).toBeTruthy();
    expect(await screen.findByText("No portal connections registered.")).toBeTruthy();
  });
});
