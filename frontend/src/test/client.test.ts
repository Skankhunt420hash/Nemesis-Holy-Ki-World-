import { describe, expect, it, vi } from "vitest";
import { ApiError, api, request, setUnauthorizedHandler, tokenStore } from "../api/client";

function mockFetch(status: number, body: unknown) {
  return vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(body === null ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

describe("api client", () => {
  it("sends the bearer token and parses JSON", async () => {
    tokenStore.set("tok123");
    const spy = mockFetch(200, { status: "ok" });
    await expect(api.health()).resolves.toEqual({ status: "ok" });
    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("/api/v1/system/health");
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer tok123");
  });

  it("maps structured backend errors to ApiError", async () => {
    mockFetch(409, { error: { code: "conflict", message: "A world with this slug already exists" } });
    const err = (await request("/worlds").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.code).toBe("conflict");
    expect(err.message).toBe("A world with this slug already exists");
  });

  it("reports network failures as backend unreachable", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("fail"));
    const err = (await api.health().catch((e: unknown) => e)) as ApiError;
    expect(err.code).toBe("network_error");
  });

  it("clears the session on 401 and notifies the handler", async () => {
    tokenStore.set("expired");
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    mockFetch(401, { error: { code: "not_authenticated", message: "Invalid or expired session" } });
    await expect(api.me()).rejects.toBeInstanceOf(ApiError);
    expect(tokenStore.get()).toBeNull();
    expect(handler).toHaveBeenCalledOnce();
    setUnauthorizedHandler(null);
  });

  it("returns undefined for 204", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    await expect(api.logout()).resolves.toBeUndefined();
  });
});
