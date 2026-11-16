import logging
from collections.abc import Callable
from pathlib import Path

from code_factory.models import Outcome, PrRef, PrState, RunFacts
from code_factory.ports import CodeHost, PrAlreadyExists, SourceControl
from code_factory.reports import StageReport
from code_factory.stages.branches import checked_task_branch
from code_factory.stages.registry import (
    Finished,
    PollResult,
    RunIntent,
    StageContext,
    StageSetupError,
    Started,
)

logger = logging.getLogger(__name__)

REUSABLE_PR_STATES = frozenset({PrState.OPEN, PrState.CHANGES_REQUESTED})
RESTORE_MESSAGE = "chore(cf): keep base-owned paths at base"
ERROR_BASE_UNKNOWN = "base_owned_paths needs the base sha from a rebase stage before publish"


class PublishExecutor:
    def __init__(
        self, source_control: SourceControl, code_host_for: Callable[[Path], CodeHost]
    ) -> None:
        self.source_control = source_control
        self.code_host_for = code_host_for

    def prepare(self, ctx: StageContext) -> RunIntent:
        self._targets(ctx)
        _restore_base(ctx)
        return RunIntent()

    def start(self, ctx: StageContext) -> Started:
        worktree, branch, checkout = self._targets(ctx)
        self.source_control.exclude_scratch(worktree)
        self._warn_on_leftovers(ctx, worktree)
        self._restore_base_owned(ctx, worktree)
        self.source_control.push(worktree, branch)
        logger.info("branch pushed for review", extra=_log_extra(ctx, branch, None))
        host = self.code_host_for(checkout)
        pr = self._reuse_or_create(ctx, host, branch)
        facts = RunFacts(pr_url=pr.url, pr_state=host.pr_state(pr.url))
        return Started(ctx.run, facts)

    def poll(self, _ctx: StageContext) -> PollResult:
        return Finished(StageReport(outcome=Outcome.OK), RunFacts())

    def cancel(self, ctx: StageContext) -> None:
        logger.warning("publish has nothing to interrupt", extra=_log_extra(ctx, None, None))

    def workdir(self, _ctx: StageContext) -> Path | None:
        return None

    def _targets(self, ctx: StageContext) -> tuple[Path, str, Path]:
        worktree, branch = ctx.task.worktree, ctx.task.branch
        checkout = ctx.config.target.checkout
        if worktree is None:
            raise StageSetupError(ctx.stage.name, "no worktree yet")
        if branch is None:
            raise StageSetupError(ctx.stage.name, "no task branch yet")
        if checkout is None:
            raise StageSetupError(ctx.stage.name, "target.checkout is not set; run init --checkout")
        return worktree, checked_task_branch(ctx.task, branch), checkout

    def _warn_on_leftovers(self, ctx: StageContext, worktree: Path) -> None:
        # uncommitted files here were never checked; publish pushes only what the checks saw
        leftovers = self.source_control.leftover_paths(worktree)
        if leftovers:
            logger.warning(
                "unverified leftovers left out of publish",
                extra={**_log_extra(ctx, ctx.task.branch, None), "count": len(leftovers)},
            )

    def _restore_base_owned(self, ctx: StageContext, worktree: Path) -> None:
        # parallel task PRs all edit these files; keeping them at base keeps each PR mergeable (L39)
        paths = ctx.config.target.base_owned_paths
        base_sha = _restore_base(ctx)
        if base_sha is None:
            return
        restored = self.source_control.restore_paths(worktree, base_sha, paths, RESTORE_MESSAGE)
        logger.info(
            "base-owned paths restored" if restored else "base-owned paths untouched",
            extra=_log_extra(ctx, ctx.task.branch, None),
        )

    def _reuse_or_create(self, ctx: StageContext, host: CodeHost, branch: str) -> PrRef:
        found = host.find_pr(branch)
        if found is not None and host.pr_state(found.url) in REUSABLE_PR_STATES:
            logger.info("pr reused", extra=_log_extra(ctx, branch, found.url))
            return self._refresh_body(ctx, host, branch, found)
        try:
            created = host.create_draft_pr(
                base=ctx.task.base_ref,
                head=branch,
                title=f"{ctx.task.id}: {ctx.task.title}",
                body=ctx.message,
            )
        except PrAlreadyExists as exists:
            raced = PrRef(url=exists.url) if exists.url else host.find_pr(branch)
            if raced is None:
                raise
            logger.info("pr reused", extra=_log_extra(ctx, branch, raced.url))
            return self._refresh_body(ctx, host, branch, raced)
        logger.info("pr created", extra=_log_extra(ctx, branch, created.url))
        return created

    def _refresh_body(self, ctx: StageContext, host: CodeHost, branch: str, pr: PrRef) -> PrRef:
        host.update_pr_body(pr.url, ctx.message)
        logger.info("pr body updated", extra=_log_extra(ctx, branch, pr.url))
        return pr


def _restore_base(ctx: StageContext) -> str | None:
    if not ctx.config.target.base_owned_paths:
        return None
    if ctx.task.base_sha is None:
        raise StageSetupError(ctx.stage.name, ERROR_BASE_UNKNOWN)
    return ctx.task.base_sha


def _log_extra(
    ctx: StageContext, branch: str | None, pr_url: str | None
) -> dict[str, str | int | None]:
    return {
        "task_id": ctx.task.id,
        "stage": ctx.stage.name,
        "attempt": ctx.task.attempt,
        "run_id": ctx.run.id,
        "branch": branch,
        "pr_url": pr_url,
    }
