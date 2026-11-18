import hashlib
from collections.abc import Sequence
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from code_factory import lifecycle
from code_factory.models import (
    FactoryConfig,
    FrozenModel,
    JournalEntry,
    ManagerMode,
    Outcome,
    Pipeline,
    Task,
)

MAX_MANAGER_TURNS_PER_STAGE = 3
PRECEDENT_LIMIT = 10
MANAGER_GRACE = timedelta(minutes=30)

SOUL_HASH_LENGTH = 12


class VerdictKind(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    ANSWER = "answer"
    ESCALATE = "escalate"


class MissingRejectNotesError(ValueError):
    def __init__(self) -> None:
        super().__init__("a reject verdict needs reject_notes")


class MissingAnswerTextError(ValueError):
    def __init__(self) -> None:
        super().__init__("an answer verdict needs answer_text")


class BlankClauseError(ValueError):
    def __init__(self) -> None:
        super().__init__("a cited clause must not be blank")


class ManagerVerdict(FrozenModel):
    verdict: VerdictKind
    reason: str = Field(min_length=1)
    clauses: list[str] = Field(default_factory=list)
    reject_notes: str | None = None
    answer_text: str | None = None

    @model_validator(mode="after")
    def check_payload(self) -> Self:
        if self.verdict is VerdictKind.REJECT and not (self.reject_notes or "").strip():
            raise MissingRejectNotesError
        if self.verdict is VerdictKind.ANSWER and not (self.answer_text or "").strip():
            raise MissingAnswerTextError
        if any(not clause.strip() for clause in self.clauses):
            raise BlankClauseError
        return self


class CandidateKind(StrEnum):
    GATE = "gate"
    QUESTIONS = "questions"
    NEEDS_HUMAN = "needs_human"


class Candidate(FrozenModel):
    task_id: str
    stage: str
    kind: CandidateKind
    journal_len: int

    @property
    def decision_id(self) -> str:
        return f"{self.task_id}-{self.stage}-{self.journal_len}"


class DecisionRecord(FrozenModel):
    kind: Literal["decision"]
    decision_id: str
    task_id: str
    stage: str
    journal_len: int
    mode: ManagerMode
    verdict: ManagerVerdict
    soul_hash: str
    thread_id: str | None
    is_applied: bool
    forced_reason: str | None
    at: AwareDatetime


class HumanOutcomeRecord(FrozenModel):
    kind: Literal["human_outcome"]
    decision_id: str
    outcome: VerdictKind
    at: AwareDatetime


class ClosedRecord(FrozenModel):
    kind: Literal["closed"]
    decision_id: str
    reason: str
    at: AwareDatetime


type ManagerRecord = Annotated[
    DecisionRecord | HumanOutcomeRecord | ClosedRecord, Field(discriminator="kind")
]


def find_candidate(
    task: Task, pipeline: Pipeline, journal: Sequence[JournalEntry]
) -> Candidate | None:
    if task.stage is None:
        return None
    kind = _candidate_kind(task, pipeline, journal)
    if kind is None:
        return None
    start = lifecycle.visit_start(journal, task.stage, task.status)
    journal_len = len(journal) if start is None else start
    return Candidate(task_id=task.id, stage=task.stage, kind=kind, journal_len=journal_len)


def _candidate_kind(
    task: Task, pipeline: Pipeline, journal: Sequence[JournalEntry]
) -> CandidateKind | None:
    if lifecycle.waiting_at_thread_gate(task, pipeline):
        return CandidateKind.GATE
    if lifecycle.needs_human(task) is not lifecycle.NeedsHuman.BLOCKED:
        return None
    last_outcome = journal[-1].outcome if journal else None
    if last_outcome is Outcome.QUESTIONS:
        return CandidateKind.QUESTIONS
    return CandidateKind.NEEDS_HUMAN


ALLOWED_VERDICTS: dict[CandidateKind, frozenset[VerdictKind]] = {
    CandidateKind.GATE: frozenset({VerdictKind.APPROVE, VerdictKind.REJECT, VerdictKind.ESCALATE}),
    CandidateKind.QUESTIONS: frozenset({VerdictKind.ANSWER, VerdictKind.ESCALATE}),
    CandidateKind.NEEDS_HUMAN: frozenset({VerdictKind.ESCALATE}),
}
_TURN_VERDICTS = frozenset({VerdictKind.REJECT, VerdictKind.ANSWER})


def settle_verdict(
    verdict: ManagerVerdict, candidate: Candidate, applied_turns: int
) -> tuple[ManagerVerdict, str | None]:
    forced_reason = _forced_reason(verdict, candidate, applied_turns)
    if forced_reason is None:
        return verdict, None
    escalation = ManagerVerdict(
        verdict=VerdictKind.ESCALATE,
        reason=f"{forced_reason}; manager said {verdict.verdict}: {verdict.reason}",
    )
    return escalation, forced_reason


def _forced_reason(verdict: ManagerVerdict, candidate: Candidate, applied_turns: int) -> str | None:
    if verdict.verdict is VerdictKind.ESCALATE:
        return None
    if candidate.kind is CandidateKind.NEEDS_HUMAN:
        return "needs_human is never decided by the manager"
    if verdict.verdict not in ALLOWED_VERDICTS[candidate.kind]:
        return f"{verdict.verdict} does not fit a {candidate.kind} candidate"
    if not any(clause.strip() for clause in verdict.clauses):
        return f"{verdict.verdict} cites no soul clause"
    if verdict.verdict in _TURN_VERDICTS and applied_turns >= MAX_MANAGER_TURNS_PER_STAGE:
        return f"manager turn cap of {MAX_MANAGER_TURNS_PER_STAGE} reached for this stage"
    return None


def _decisions(records: Sequence[ManagerRecord]) -> list[DecisionRecord]:
    return [record for record in records if isinstance(record, DecisionRecord)]


def applied_turns(records: Sequence[ManagerRecord], task_id: str, stage: str) -> int:
    return sum(
        1
        for record in _decisions(records)
        if record.task_id == task_id
        and record.stage == stage
        and record.is_applied
        and record.verdict.verdict in _TURN_VERDICTS
    )


class Hold(StrEnum):
    NONE = "none"
    STOPPED = "stopped"
    NEW_RUNS_PAUSED = "new_runs_paused"


def hold_for(is_stopped: bool, is_usage_paused: bool, is_day_over_budget: bool) -> Hold:
    if is_stopped:
        return Hold.STOPPED
    if is_usage_paused or is_day_over_budget:
        return Hold.NEW_RUNS_PAUSED
    return Hold.NONE


class Action(StrEnum):
    NONE = "none"
    RUN = "run"
    APPLY_STORED = "apply_stored"


def next_action(
    records: Sequence[ManagerRecord], candidate: Candidate, mode: ManagerMode
) -> Action:
    stored = _decision_for(records, candidate.decision_id)
    if stored is None:
        return Action.RUN
    if stored.is_applied or stored.verdict.verdict is VerdictKind.ESCALATE:
        return Action.NONE
    if mode is ManagerMode.AUTONOMOUS:
        return Action.APPLY_STORED
    return Action.NONE


def _decision_for(records: Sequence[ManagerRecord], decision_id: str) -> DecisionRecord | None:
    matching = [record for record in _decisions(records) if record.decision_id == decision_id]
    return matching[-1] if matching else None


class Soul(FrozenModel):
    text: str
    hash: str


def assemble_soul(floor: str, global_soul: str, project_soul: str | None) -> Soul:
    layers = [
        f"# Floor: hard stops, always escalate\n\n{floor}",
        f"# Global soul\n\n{global_soul}",
    ]
    if project_soul is not None:
        layers.append(f"# Project soul\n\n{project_soul}")
    text = "\n\n".join(layers)
    digest = hashlib.sha256(text.encode()).hexdigest()
    return Soul(text=text, hash=digest[:SOUL_HASH_LENGTH])


class AgreementReport(FrozenModel):
    approved_total: int
    approved_agreed: int
    rejected_total: int
    rejected_agreed: int
    escalated_then_approved: int
    escalated_then_rejected: int
    undecided_by_human: int
    closed: int
    applied_approved: int
    applied_rejected: int
    applied_answered: int


def agreement_report(records: Sequence[ManagerRecord]) -> AgreementReport:
    human_outcomes = {
        record.decision_id: record.outcome
        for record in records
        if isinstance(record, HumanOutcomeRecord)
    }
    shadow: dict[str, DecisionRecord] = {}
    for record in _decisions(records):
        if record.mode is ManagerMode.SHADOW and record.verdict.verdict is not VerdictKind.ANSWER:
            shadow.setdefault(record.decision_id, record)
    closed_ids = {record.decision_id for record in records if isinstance(record, ClosedRecord)}
    counted = {
        decision_id: record
        for decision_id, record in shadow.items()
        if decision_id in human_outcomes or decision_id not in closed_ids
    }
    pairs = [
        (record.verdict.verdict, human_outcomes.get(record.decision_id))
        for record in counted.values()
    ]
    decided = [(proposed, human) for proposed, human in pairs if human is not None]
    approved = [human for proposed, human in decided if proposed is VerdictKind.APPROVE]
    rejected = [human for proposed, human in decided if proposed is VerdictKind.REJECT]
    escalated = [human for proposed, human in decided if proposed is VerdictKind.ESCALATE]
    applied = list(_applied_verdicts(records).values())
    return AgreementReport(
        approved_total=len(approved),
        approved_agreed=approved.count(VerdictKind.APPROVE),
        rejected_total=len(rejected),
        rejected_agreed=rejected.count(VerdictKind.REJECT),
        escalated_then_approved=escalated.count(VerdictKind.APPROVE),
        escalated_then_rejected=escalated.count(VerdictKind.REJECT),
        undecided_by_human=len(pairs) - len(decided),
        closed=len(shadow) - len(counted),
        applied_approved=applied.count(VerdictKind.APPROVE),
        applied_rejected=applied.count(VerdictKind.REJECT),
        applied_answered=applied.count(VerdictKind.ANSWER),
    )


def _applied_verdicts(records: Sequence[ManagerRecord]) -> dict[str, VerdictKind]:
    return {
        record.decision_id: record.verdict.verdict
        for record in _decisions(records)
        if record.is_applied
    }


def is_awaiting_manager(
    candidate: Candidate | None,
    records: Sequence[ManagerRecord],
    mode: ManagerMode | None,
    entered_at: datetime | None,
    now: datetime,
) -> bool:
    if mode is not ManagerMode.AUTONOMOUS or candidate is None or entered_at is None:
        return False
    stored = _decision_for(records, candidate.decision_id)
    if stored is not None and stored.verdict.verdict is VerdictKind.ESCALATE:
        return False
    return now - entered_at < MANAGER_GRACE


def is_autonomous(config: FactoryConfig) -> bool:
    return config.manager is not None and config.manager.mode is ManagerMode.AUTONOMOUS
