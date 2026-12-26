// The handle check, for the demo page only. It repeats src/tekmeria/contract/handles.py so a
// visitor can try it in the browser, which works because the demo key is public. A real
// installation's key never leaves its server.
const DEMO_KEY = "tekmeria-demo-key-public-not-secret";
const ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz";
const HANDLE =
  /^((?:pmid|pmcid|ppr|nct|setid):[A-Za-z0-9-]+(?:@[A-Za-z0-9.-]+)?\/[a-z0-9_]+(?:\.[a-z0-9_]+)*)~([0-9a-hjkmnp-tv-z]{5})$/;

export type HandleCheck = "genuine" | "forged" | "malformed";

async function checkCode(locator: string): Promise<string> {
  const encoder = new TextEncoder();
  const algorithm = { name: "HMAC", hash: "SHA-256" };
  const key = await crypto.subtle.importKey("raw", encoder.encode(DEMO_KEY), algorithm, false, [
    "sign",
  ]);
  const digest = await crypto.subtle.sign(algorithm, key, encoder.encode(locator));
  const bits = new DataView(digest).getUint32(0) >>> 7; // the first 25 bits
  return [20, 15, 10, 5, 0].map((shift) => ALPHABET[(bits >>> shift) & 31]).join("");
}

export async function checkHandle(text: string): Promise<HandleCheck> {
  const match = HANDLE.exec(text);
  if (!match) return "malformed";
  return (await checkCode(match[1])) === match[2] ? "genuine" : "forged";
}
