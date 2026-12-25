import { describe, expect, it } from "vitest";
import { roleCan } from "./auth";

describe("roleCan mirrors the backend role matrix", () => {
  it("only owners manage quotas", () => {
    expect(roleCan("owner", "quotas:manage")).toBe(true);
    expect(roleCan("admin", "quotas:manage")).toBe(false);
  });
  it("members can create workspaces but not read audit logs", () => {
    expect(roleCan("member", "workspace:create")).toBe(true);
    expect(roleCan("member", "audit:read")).toBe(false);
  });
  it("viewers and anonymous users get nothing", () => {
    expect(roleCan("viewer", "workspace:create")).toBe(false);
    expect(roleCan(undefined, "usage:read")).toBe(false);
  });
});
