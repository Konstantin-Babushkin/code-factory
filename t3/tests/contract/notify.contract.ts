// The contract of the notify port: one suite, run on the fake and on the real adapter (t3/tests/notify-contract.test.ts).
// What the pipeline may rely on, in cases a person would name.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import type { NotifyPort } from "../../workflows/lib/ports/notify.ts";
import type { TelegramAnswer } from "../fakes/notify.ts";

export const TOKEN = "123456:SECRET-token_value";

export type Scene = {
  readonly port: NotifyPort;
  // Everything the adapter logged during the scene.
  readonly logs: ReadonlyArray<string>;
  // How many requests reached the (stand-in) Telegram API.
  readonly requests: () => number;
  readonly close: () => Promise<void>;
};

export type NotifySubject = {
  readonly name: string;
  readonly open: (answer: TelegramAnswer, isConfigured: boolean) => Promise<Scene>;
};

const inScene = async (subject: NotifySubject, answer: TelegramAnswer, isConfigured: boolean, body: (scene: Scene) => Promise<void>): Promise<void> => {
  const scene = await subject.open(answer, isConfigured);
  try {
    await body(scene);
  } finally {
    await scene.close();
  }
};

export const notifyContract = (subject: NotifySubject): void => {
  describe(`notify port: ${subject.name}`, () => {
    const cases: ReadonlyArray<readonly [string, TelegramAnswer, unknown]> = [
      ["a message Telegram accepts is sent", { kind: "ok" }, { kind: "sent" }],
      ["a 200 answer with ok false is rejected with status 200", { kind: "not-ok" }, { kind: "rejected", status: 200 }],
      ["a 429 answer is rejected with status 429", { kind: "status", status: 429 }, { kind: "rejected", status: 429 }],
      ["a 500 answer is rejected with status 500", { kind: "status", status: 500 }, { kind: "rejected", status: 500 }],
      ["a refused connection is failed", { kind: "unreachable" }, { kind: "failed" }],
    ];
    for (const [name, answer, want] of cases) {
      test(name, async () => {
        await inScene(subject, answer, true, async ({ port }) => {
          assert.deepEqual(await port.send("hello"), want);
        });
      });
    }

    test("with no token or chat configured the message is only logged, and nothing is sent", async () => {
      await inScene(subject, { kind: "ok" }, false, async ({ port, requests }) => {
        assert.deepEqual(await port.send("hello"), { kind: "logged" });
        assert.equal(requests(), 0);
      });
    });

    test("a configured send makes exactly one request", async () => {
      await inScene(subject, { kind: "ok" }, true, async ({ port, requests }) => {
        await port.send("hello");
        assert.equal(requests(), 1);
      });
    });

    for (const [name, answer, isConfigured] of [
      ["accepted", { kind: "ok" }, true], ["not ok", { kind: "not-ok" }, true], ["429", { kind: "status", status: 429 }, true],
      ["500", { kind: "status", status: 500 }, true], ["unreachable", { kind: "unreachable" }, true], ["logged", { kind: "ok" }, false],
    ] as const) {
      test(`the token appears nowhere in the result or the logs: ${name}`, async () => {
        await inScene(subject, answer, isConfigured, async ({ port, logs }) => {
          const result = JSON.stringify(await port.send("hello"));
          assert.ok(!result.includes(TOKEN), result);
          assert.ok(!result.includes("api.telegram.org") && !result.includes("/bot"), result);
          assert.ok(!logs.join("\n").includes(TOKEN), logs.join("\n"));
        });
      });
    }
  });
};
