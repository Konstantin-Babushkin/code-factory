// The digest of an operator message for the shift log and the run log: enough to tell two messages apart, never the text.
import { createHash } from "node:crypto";

export const textDigest = (text: string): string => `sha256:${createHash("sha256").update(text).digest("hex").slice(0, 12)}`;
