import { describe, expect, it } from "vitest";
import { validateFile } from "./upload";

const file = (name: string, size: number) => {
  const f = new File(["x"], name);
  Object.defineProperty(f, "size", { value: size });
  return f;
};

describe("validateFile", () => {
  it("accepts supported types case-insensitively", () => {
    expect(validateFile(file("Policy.PDF", 1000))).toBeNull();
    expect(validateFile(file("notes.md", 10))).toBeNull();
  });
  it.each([
    ["malware.exe", 10, /unsupported/],
    ["archive.pdf.zip", 10, /unsupported/],
    ["noext", 10, /unsupported/],
    ["big.pdf", 51 * 1024 * 1024, /50 MB/],
    ["empty.txt", 0, /empty/],
  ])("rejects %s", (name, size, msg) => {
    expect(validateFile(file(name, size))).toMatch(msg);
  });
});
