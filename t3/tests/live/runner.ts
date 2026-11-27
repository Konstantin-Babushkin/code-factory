// Runs the live contract scenes (`make contract.live`, cf-ports task 10): each scene is a check of one port against the
// live system it wraps. A scene is retried a bounded number of times (attempt count and last error in the output), is
// skipped with a reason when this host lacks what it needs (a token, a config), and any failure makes the run exit 1.
export type Scene = {
  readonly name: string;
  // null: run it. A text: this host cannot run it (a missing token or config); the text is printed as the reason.
  readonly skipReason: () => Promise<string | null>;
  // Throws when the live system does not behave as the port promises.
  readonly run: () => Promise<void>;
  // Undoes what a failed attempt left on the live system, so the next attempt starts clean.
  readonly cleanup?: () => Promise<void>;
};

export type SceneResult = {
  readonly name: string;
  readonly status: "passed" | "skipped" | "failed";
  readonly attempts: number;
  readonly lastError: string | null;
  readonly skipReason: string | null;
};

export type RunnerConfig = {
  readonly maxAttempts: number;
  readonly backoffMs: number;
  readonly sleep: (ms: number) => Promise<void>;
  readonly print: (line: string) => void;
};

const messageOf = (error: unknown): string => (error instanceof Error ? error.message : String(error));

const runScene = async (scene: Scene, cfg: RunnerConfig): Promise<SceneResult> => {
  const tag = `scene ${scene.name}:`;
  let reason: string | null;
  try {
    reason = await scene.skipReason();
  } catch (error) {
    const lastError = `cannot decide whether to run: ${messageOf(error)}`;
    cfg.print(`${tag} FAILED, ${lastError}`);
    return { name: scene.name, status: "failed", attempts: 0, lastError, skipReason: null };
  }
  if (reason !== null) {
    cfg.print(`${tag} skipped: ${reason}`);
    return { name: scene.name, status: "skipped", attempts: 0, lastError: null, skipReason: reason };
  }
  let lastError = "";
  for (let attempt = 1; attempt <= cfg.maxAttempts; attempt++) {
    try {
      await scene.run();
      cfg.print(`${tag} passed (attempt ${attempt}/${cfg.maxAttempts})`);
      return { name: scene.name, status: "passed", attempts: attempt, lastError: lastError === "" ? null : lastError, skipReason: null };
    } catch (error) {
      lastError = messageOf(error);
      cfg.print(`${tag} attempt ${attempt}/${cfg.maxAttempts} failed: ${lastError}`);
    }
    try {
      await scene.cleanup?.();
    } catch (error) {
      cfg.print(`${tag} cleanup after attempt ${attempt} failed: ${messageOf(error)}`);
    }
    if (attempt < cfg.maxAttempts) await cfg.sleep(cfg.backoffMs * attempt);
  }
  cfg.print(`${tag} FAILED after ${cfg.maxAttempts}/${cfg.maxAttempts} attempts, last error: ${lastError}`);
  return { name: scene.name, status: "failed", attempts: cfg.maxAttempts, lastError, skipReason: null };
};

export const runScenes = async (scenes: ReadonlyArray<Scene>, cfg: RunnerConfig): Promise<{ readonly results: ReadonlyArray<SceneResult>; readonly exitCode: 0 | 1 }> => {
  const results: SceneResult[] = [];
  for (const scene of scenes) results.push(await runScene(scene, cfg));
  const count = (status: SceneResult["status"]): number => results.filter((r) => r.status === status).length;
  cfg.print(`contract.live: ${count("passed")} passed, ${count("skipped")} skipped, ${count("failed")} failed`);
  return { results, exitCode: count("failed") === 0 ? 0 : 1 };
};
