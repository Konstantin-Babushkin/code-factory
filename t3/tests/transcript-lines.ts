export const SG = "Asia/Singapore";
export const at = (iso: string): number => Date.parse(iso);

export const line = (over: Record<string, unknown> = {}, usage: Record<string, unknown> = {}) =>
  JSON.stringify({
    type: "assistant",
    timestamp: "2026-11-26T17:04:08.583Z",
    message: {
      id: "msg_1",
      model: "claude-opus-5-5",
      usage: {
        input_tokens: 2,
        output_tokens: 370,
        cache_creation_input_tokens: 20291,
        cache_read_input_tokens: 28435,
        cache_creation: { ephemeral_5m_input_tokens: 0, ephemeral_1h_input_tokens: 20291 },
        ...usage,
      },
    },
    ...over,
  });
