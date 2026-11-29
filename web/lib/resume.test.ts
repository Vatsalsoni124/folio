import { describe, expect, it } from "vitest";
import { targetSchema, validateFile } from "./resume";

describe("resume input", () => {
  it("accepts a document with an upper-case extension and rejects empty, oversized or unsupported files", () => {
    expect(validateFile(new File(["PDF"], "Resume.PDF"))).toBeNull();
    expect(validateFile(new File([], "empty.docx"))).toMatch(/empty/i);
    expect(validateFile(new File(["data"], "profile.txt"))).toMatch(/PDF or DOCX/);
    expect(validateFile(new File([new Uint8Array(8 * 1024 * 1024 + 1)], "long.pdf"))).toMatch(/8 MB/);
  });
  it("allows a standalone analysis and enforces input limits", () => {
    expect(targetSchema.parse({ title: "", job_description: "  " })).toEqual({ title: "", job_description: "" });
    expect(targetSchema.safeParse({ title: "x".repeat(181), job_description: "" }).success).toBe(false);
  });
});
