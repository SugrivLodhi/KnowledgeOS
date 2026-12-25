import { describe, expect, it } from "vitest";
import { safeNext } from "./login-form";
import { registerSchema } from "./register-form";

describe("safeNext", () => {
  it.each([
    ["/knowledge/123", "/knowledge/123"],
    [null, "/dashboard"],
    ["https://evil.example", "/dashboard"],
    ["//evil.example", "/dashboard"],
    ["/\\evil.example", "/dashboard"],
    ["javascript:alert(1)", "/dashboard"],
  ])("%s -> %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });
});

describe("registerSchema", () => {
  const valid = { full_name: "Ada", email: "ada@example.com", password: "Sufficient1x" };
  it("accepts a strong password", () => {
    expect(registerSchema.safeParse(valid).success).toBe(true);
  });
  it.each([
    ["short", "Short1"],
    ["no uppercase", "lowercase123"],
    ["no digit", "NoDigitsHere"],
  ])("rejects %s", (_, password) => {
    expect(registerSchema.safeParse({ ...valid, password }).success).toBe(false);
  });
  it("rejects invalid email and blank name", () => {
    expect(registerSchema.safeParse({ ...valid, email: "nope" }).success).toBe(false);
    expect(registerSchema.safeParse({ ...valid, full_name: "   " }).success).toBe(false);
  });
});
