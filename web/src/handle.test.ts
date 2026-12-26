// @vitest-environment node
import { describe, expect, it } from "vitest";
import { checkHandle } from "./handle";
import type { AuditReport } from "./report";
import demo from "./test/fixtures/demo-report.json";

describe("checkHandle", () => {
  // The fixture's handles were issued and judged by the Python server.
  const citations = (demo as AuditReport).claims.flatMap((claim) => claim.citations);

  it.each(citations.map((c) => [c.handle, c.verdict]))("agrees with the server on %s", async (handle, verdict) => {
    const rejected = verdict === "forged" || verdict === "malformed";
    expect(await checkHandle(handle)).toBe(rejected ? verdict : "genuine");
  });

  it("rejects a genuine code moved to another paper", async () => {
    expect(await checkHandle("pmid:30831579/abstract.7~ae2tc")).toBe("forged");
  });
});
