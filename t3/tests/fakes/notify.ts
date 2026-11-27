// A fake of the notify port: the test says how Telegram answers; the contract suite keeps it honest.
import type { NotifyPort, NotifyResult } from "../../workflows/lib/ports/notify.ts";

export type TelegramAnswer =
  | { readonly kind: "ok" }
  | { readonly kind: "not-ok" }
  | { readonly kind: "status"; readonly status: number }
  | { readonly kind: "unreachable" };

export class FakeNotify implements NotifyPort {
  readonly delivered: string[] = [];
  requests = 0;
  private readonly answer: TelegramAnswer;
  private readonly isConfigured: boolean;

  constructor(answer: TelegramAnswer, isConfigured: boolean = true) {
    this.answer = answer;
    this.isConfigured = isConfigured;
  }

  async send(text: string): Promise<NotifyResult> {
    if (!this.isConfigured) return { kind: "logged" };
    this.requests += 1;
    switch (this.answer.kind) {
      case "ok":
        this.delivered.push(text);
        return { kind: "sent" };
      case "not-ok":
        return { kind: "rejected", status: 200 };
      case "status":
        return { kind: "rejected", status: this.answer.status };
      case "unreachable":
        return { kind: "failed" };
    }
  }
}
