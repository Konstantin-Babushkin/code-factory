// A fake of the Telegram bot port (lib/ports/telegram.ts): the test says which updates the operator has sent and how Telegram
// answers; the contract suite (tests/contract/telegram.contract.ts) keeps it honest. A poll with nothing to return blocks in the real
// API until an update arrives or its timeout passes: the fake does the same through `longPoll`, which the test's clock implements.
import type { CallResult, TelegramPort, TelegramUpdate, UpdatesResult } from "../../workflows/lib/ports/telegram.ts";
import type { TelegramAnswer, TelegramScene } from "../contract/telegram.contract.ts";

export type SentMessage = { readonly chatId: string; readonly text: string; readonly replyTo: number | null };

export class FakeTelegram implements TelegramPort, TelegramScene {
  readonly port: TelegramPort = this;
  readonly logs: string[] = [];
  readonly sentMessages: SentMessage[] = [];
  readonly typedChats: string[] = [];
  readonly polls: Array<{ readonly offset: number | null; readonly timeoutSeconds: number }> = [];
  // Waits for the poll's timeout, or for `woken` (an update arrived); the default does not wait.
  longPoll: (timeoutSeconds: number, woken: Promise<void>) => Promise<void> = async () => {};
  // Called after a message or a typing action was accepted.
  onSent: (kind: "message" | "typing") => void = () => {};
  private held: TelegramUpdate[] = [];
  private wakePoll: (() => void) | null = null;
  private answer: TelegramAnswer = { kind: "ok" };
  private count = 0;
  private inFlightPolls = 0;
  // The most `getUpdates` calls that were open at once: Telegram answers a second consumer of a token with 409.
  maxConcurrentPolls = 0;

  holding(updates: ReadonlyArray<TelegramUpdate>): void {
    this.held = [...this.held, ...updates];
    this.wakePoll?.();
  }

  answering(answer: TelegramAnswer): void {
    this.answer = answer;
  }

  requests(): number {
    return this.count;
  }

  sent(): ReadonlyArray<SentMessage> {
    return this.sentMessages;
  }

  typed(): ReadonlyArray<string> {
    return this.typedChats;
  }

  async close(): Promise<void> {}

  private refusal(method: string): { readonly ok: false; readonly reason: string } | null {
    this.count += 1;
    switch (this.answer.kind) {
      case "ok": return null;
      case "not-ok": return { ok: false, reason: `telegram ${method} refused: status 200, no description` };
      case "status": return { ok: false, reason: `telegram ${method} refused: status ${this.answer.status}, no description` };
      case "unreachable": return { ok: false, reason: `telegram ${method} failed: connect refused` };
    }
  }

  async getUpdates(offset: number | null, timeoutSeconds: number): Promise<UpdatesResult> {
    this.polls.push({ offset, timeoutSeconds });
    this.inFlightPolls += 1;
    this.maxConcurrentPolls = Math.max(this.maxConcurrentPolls, this.inFlightPolls);
    try {
      return await this.poll(offset, timeoutSeconds);
    } finally {
      this.inFlightPolls -= 1;
    }
  }

  private async poll(offset: number | null, timeoutSeconds: number): Promise<UpdatesResult> {
    const refused = this.refusal("getUpdates");
    if (refused !== null) return refused;
    if (offset !== null) this.held = this.held.filter((u) => u.updateId >= offset);
    if (this.held.length === 0) {
      const woken = new Promise<void>((resolve) => { this.wakePoll = resolve; });
      await this.longPoll(timeoutSeconds, woken);
      this.wakePoll = null;
    }
    return { ok: true, updates: this.held };
  }

  async sendMessage(chatId: string, text: string, replyToMessageId: number | null): Promise<CallResult> {
    const refused = this.refusal("sendMessage");
    if (refused !== null) return refused;
    this.sentMessages.push({ chatId, text, replyTo: replyToMessageId });
    this.onSent("message");
    return { ok: true };
  }

  async sendTyping(chatId: string): Promise<CallResult> {
    const refused = this.refusal("sendChatAction");
    if (refused !== null) return refused;
    this.typedChats.push(chatId);
    this.onSent("typing");
    return { ok: true };
  }
}
