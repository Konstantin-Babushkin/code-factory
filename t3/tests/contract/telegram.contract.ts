// The contract of the Telegram bot port: one suite, run on the fake and on the real adapter (t3/tests/telegram-contract.test.ts).
// What the chat bridge may rely on, in cases a person would name.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import type { TelegramPort, TelegramUpdate } from "../../workflows/lib/ports/telegram.ts";

export const TOKEN = "987654:SECRET-chat-token_value";

export type TelegramAnswer =
  | { readonly kind: "ok" }
  | { readonly kind: "not-ok" }
  | { readonly kind: "status"; readonly status: number }
  | { readonly kind: "unreachable" };

export type TelegramScene = {
  readonly port: TelegramPort;
  // Everything the adapter logged during the scene.
  readonly logs: ReadonlyArray<string>;
  // The operator's updates Telegram holds until they are confirmed by an offset.
  holding(updates: ReadonlyArray<TelegramUpdate>): void;
  answering(answer: TelegramAnswer): void;
  // How many requests reached the (stand-in) Telegram API.
  requests(): number;
  sent(): ReadonlyArray<{ readonly chatId: string; readonly text: string; readonly replyTo: number | null }>;
  typed(): ReadonlyArray<string>;
  close(): Promise<void>;
};

export type TelegramSubject = { readonly name: string; readonly open: () => Promise<TelegramScene> };

const inScene = async (subject: TelegramSubject, body: (scene: TelegramScene) => Promise<void>): Promise<void> => {
  const scene = await subject.open();
  try {
    await body(scene);
  } finally {
    await scene.close();
  }
};

const text = (updateId: number, messageId: number, words: string): TelegramUpdate => ({
  updateId, message: { messageId, chatId: "-1001", fromId: "42", text: words },
});

export const telegramContract = (subject: TelegramSubject): void => {
  describe(`telegram port: ${subject.name}`, () => {
    test("held updates come back with their ids, chat, sender and text", async () => {
      await inScene(subject, async (scene) => {
        scene.holding([text(7, 70, "approve T-0001")]);
        assert.deepEqual(await scene.port.getUpdates(null, 1), { ok: true, updates: [text(7, 70, "approve T-0001")] });
      });
    });

    test("a message without text has a null text, and an update that is not a message has a null message", async () => {
      await inScene(subject, async (scene) => {
        const photo: TelegramUpdate = { updateId: 8, message: { messageId: 80, chatId: "-1001", fromId: "42", text: null } };
        const edit: TelegramUpdate = { updateId: 9, message: null };
        scene.holding([photo, edit]);
        assert.deepEqual(await scene.port.getUpdates(null, 1), { ok: true, updates: [photo, edit] });
      });
    });

    test("an offset confirms every update below it: they are not returned again", async () => {
      await inScene(subject, async (scene) => {
        scene.holding([text(1, 10, "a"), text(2, 11, "b"), text(3, 12, "c")]);
        assert.deepEqual(await scene.port.getUpdates(3, 1), { ok: true, updates: [text(3, 12, "c")] });
        assert.deepEqual(await scene.port.getUpdates(4, 1), { ok: true, updates: [] });
      });
    });

    test("no update is an empty list, not a failure", async () => {
      await inScene(subject, async (scene) => {
        assert.deepEqual(await scene.port.getUpdates(null, 1), { ok: true, updates: [] });
      });
    });

    test("a reply is sent to the chat as a reply to the message, and a plain message has no reply target", async () => {
      await inScene(subject, async (scene) => {
        assert.deepEqual(await scene.port.sendMessage("-1001", "done", 70), { ok: true });
        assert.deepEqual(await scene.port.sendMessage("-1001", "hello", null), { ok: true });
        assert.deepEqual(scene.sent(), [{ chatId: "-1001", text: "done", replyTo: 70 }, { chatId: "-1001", text: "hello", replyTo: null }]);
      });
    });

    test("typing is sent to the chat", async () => {
      await inScene(subject, async (scene) => {
        assert.deepEqual(await scene.port.sendTyping("-1001"), { ok: true });
        assert.deepEqual(scene.typed(), ["-1001"]);
      });
    });

    const refusals: ReadonlyArray<readonly [string, TelegramAnswer]> = [
      ["a 200 answer with ok false", { kind: "not-ok" }], ["a 409 answer (another consumer of the token)", { kind: "status", status: 409 }],
      ["a 429 answer", { kind: "status", status: 429 }], ["a 500 answer", { kind: "status", status: 500 }], ["a refused connection", { kind: "unreachable" }],
    ];
    for (const [name, answer] of refusals) {
      test(`${name} fails every call with a reason and sends nothing`, async () => {
        await inScene(subject, async (scene) => {
          scene.answering(answer);
          const results = [await scene.port.getUpdates(null, 1), await scene.port.sendMessage("-1001", "x", 1), await scene.port.sendTyping("-1001")];
          for (const r of results) assert.ok(!r.ok && r.reason !== "", JSON.stringify(r));
          assert.deepEqual(scene.sent(), []);
          assert.deepEqual(scene.typed(), []);
        });
      });

      test(`the token appears nowhere in the results or the logs: ${name}`, async () => {
        await inScene(subject, async (scene) => {
          scene.answering(answer);
          const results = JSON.stringify([await scene.port.getUpdates(null, 1), await scene.port.sendMessage("-1001", "x", 1), await scene.port.sendTyping("-1001")]);
          assert.ok(!results.includes(TOKEN) && !results.includes("/bot"), results);
          assert.ok(!scene.logs.join("\n").includes(TOKEN), scene.logs.join("\n"));
        });
      });
    }

    test("each call makes exactly one request", async () => {
      await inScene(subject, async (scene) => {
        await scene.port.getUpdates(null, 1);
        await scene.port.sendMessage("-1001", "x", null);
        await scene.port.sendTyping("-1001");
        assert.equal(scene.requests(), 3);
      });
    });
  });
};
