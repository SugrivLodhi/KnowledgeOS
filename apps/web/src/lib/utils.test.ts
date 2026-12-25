import { describe, expect, it } from "vitest";
import { cn, formatBytes, formatNumber, formatRelative, formatUsd } from "./utils";

describe("formatters", () => {
  it("formats bytes with binary units", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(50 * 1024 * 1024)).toBe("50 MB");
  });

  it("formats relative times", () => {
    const now = Date.parse("2026-01-10T12:00:00Z");
    expect(formatRelative(null)).toBe("never");
    expect(formatRelative("2026-01-10T11:59:30Z", now)).toBe("just now");
    expect(formatRelative("2026-01-10T11:00:00Z", now)).toBe("1 hour ago");
    expect(formatRelative("2026-01-07T12:00:00Z", now)).toBe("3 days ago");
  });

  it("handles missing numbers and currency precision", () => {
    expect(formatNumber(undefined)).toBe("—");
    expect(formatUsd(null)).toBe("—");
    expect(formatUsd(0.0123)).toContain("0.0123");
    expect(formatUsd(12.5)).toContain("12.50");
  });

  it("merges tailwind classes", () => {
    expect(cn("px-2", "px-4", false && "hidden")).toBe("px-4");
  });
});
