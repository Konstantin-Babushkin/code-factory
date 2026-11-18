import html
import json
import re
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

import pytest
from fakes import (
    CreatedPr,
    FakeAgentIDE,
    FakeCodeHost,
    FakeNotifier,
    FakeSourceControl,
    SentMessage,
    StartedThread,
)
from gitrepos import Repos, commit_file, git, make_conflict, make_repos, publish_base
from http_stub import Reply, serve
from stubs import Route, make_dispatch_stub, stub_env, write_script

from code_factory.clients.git import PROGRAM, GitClient
from code_factory.clients.github import GitHubClient
from code_factory.clients.t3 import T3Client
from code_factory.clients.telegram import TelegramClient
from code_factory.models import (
    CheckState,
    Clean,
    Conflict,
    Organize,
    PrCheck,
    PrRef,
    PrState,
    ThreadSpec,
    ThreadState,
    ThreadStatus,
)
from code_factory.ports import (
    AgentIDE,
    AgentIDEOutcomeUnknown,
    AgentIDEUnavailable,
    CodeHost,
    CodeHostError,
    Notifier,
    NotifierError,
    PrAlreadyExists,
    PushRejected,
    SourceControl,
    SourceControlError,
    ThreadBranchTaken,
    ThreadNotFound,
)

T3_FIXTURES = Path(__file__).parent / "fixtures" / "t3"
GH_FIXTURES = Path(__file__).parent / "fixtures" / "gh"
CHECKOUT = Path("/factory/repos/spike")
BRANCH = "cf/T-0001"
TASK_ID = "T-0001"
SPEC = ThreadSpec("0001 discuss · Sample task", "main", BRANCH, TASK_ID)
KNOWN_THREAD_ID = "mcp:00000000-0000-4000-8000-000000000001"
ALREADY_EXISTS_OUTPUT = "ProjectAlreadyExistsError: project already exists"


def t3_fixture(name: str) -> str:
    return (T3_FIXTURES / name).read_text(encoding="utf-8")


def idle_thread_state() -> ThreadState:
    shown = json.loads(t3_fixture("thread_show_idle.json"))
    return ThreadState(
        thread_id=KNOWN_THREAD_ID,
        status=ThreadStatus.IDLE,
        last_activity=datetime(2026, 11, 6, 4, 36, 29, 652000, tzinfo=UTC),
        last_message=shown["messages"][0]["text"],
        branch="cf/spike-1",
        worktree_path=Path("/home/factory/.t3/worktrees/spike/cf-spike-1"),
        latest_run_id=shown["thread"]["latestRunId"],
        active_run_id=None,
        link=shown["thread"]["link"],
    )


@dataclass(frozen=True)
class IdeWorld:
    branch_holder: str | None = None
    shown: ThreadState | None = None
    is_send_timing_out: bool = False
    is_server_down: bool = False


IdeBuilder = Callable[[IdeWorld], AgentIDE]


def fake_ide(world: IdeWorld) -> FakeAgentIDE:
    ide = FakeAgentIDE()
    if world.branch_holder is not None:
        ide.threads[BRANCH] = world.branch_holder
    if world.shown is not None:
        ide.states[world.shown.thread_id] = deque([world.shown])
    if world.is_send_timing_out:
        ide.is_send_timing_out = True
    if world.is_server_down:
        ide.error = AgentIDEUnavailable("thread list", "server down")
    return ide


@pytest.fixture(params=["fake", "t3-stub"])
def build_ide(request: pytest.FixtureRequest, tmp_path: Path) -> IdeBuilder:
    if request.param == "fake":
        return fake_ide

    def build(world: IdeWorld) -> AgentIDE:
        if world.is_send_timing_out:
            (tmp_path / "bin").mkdir()
            hang = write_script(tmp_path / "bin" / "t3-hang", "exec sleep 30")
            return T3Client((str(hang),), env=stub_env(), timeout_seconds=0.5)
        if world.is_server_down:
            down = make_dispatch_stub(
                tmp_path / "bin",
                "t3",
                [Route("*", stderr=t3_fixture("err_server_down.txt"), exit_code=1)],
            )
            return T3Client((str(down.script),), env=stub_env(), timeout_seconds=5)
        listed = (
            [{"threadId": world.branch_holder, "title": SPEC.title}] if world.branch_holder else []
        )
        routes = [
            Route("thread list *", stdout=json.dumps(listed)),
            Route("thread start *", stdout=t3_fixture("thread_start.json")),
            Route("thread show nope *", stderr=t3_fixture("err_thread_gone.txt"), exit_code=1),
            Route("thread send nope *", stderr=t3_fixture("err_send_not_found.txt"), exit_code=1),
            Route("project add *", stdout=ALREADY_EXISTS_OUTPUT, exit_code=1),
        ]
        if world.branch_holder is not None:
            holder = json.loads(t3_fixture("thread_show_idle.json"))
            holder["thread"]["branch"] = BRANCH
            routes.append(Route(f"thread show {world.branch_holder} *", stdout=json.dumps(holder)))
        if world.shown is not None:
            routes += [
                Route(
                    f"thread show {world.shown.thread_id} *",
                    stdout=t3_fixture("thread_show_idle.json"),
                ),
                Route(
                    f"thread send {world.shown.thread_id} *",
                    stdout=t3_fixture("thread_send.json"),
                ),
            ]
        stub = make_dispatch_stub(tmp_path / "bin", "t3", routes)
        return T3Client((str(stub.script),), env=stub_env(), timeout_seconds=5)

    return build


def test_a_free_branch_has_no_thread_and_a_thread_can_be_started(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld())

    assert ide.find_thread(CHECKOUT, BRANCH, TASK_ID) is None
    started = ide.start_thread(CHECKOUT, "go", SPEC)

    assert started.thread_id != ""


def test_a_send_that_times_out_has_an_unknown_outcome(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld(is_send_timing_out=True))

    with pytest.raises(AgentIDEOutcomeUnknown) as caught:
        ide.send(KNOWN_THREAD_ID, "continue")

    assert not isinstance(caught.value, AgentIDEUnavailable)
    assert caught.value.operation == "thread send"


def test_a_taken_branch_is_found_and_cannot_start_a_second_thread(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld(branch_holder="mcp:taken"))

    assert ide.find_thread(CHECKOUT, BRANCH, TASK_ID) == "mcp:taken"
    with pytest.raises(ThreadBranchTaken) as taken:
        ide.start_thread(CHECKOUT, "go", SPEC)

    assert taken.value.branch == BRANCH
    assert taken.value.thread_id == "mcp:taken"


def test_show_returns_the_scripted_thread_state(build_ide: IdeBuilder) -> None:
    expected = idle_thread_state()
    ide = build_ide(IdeWorld(shown=expected))

    assert ide.show(KNOWN_THREAD_ID) == expected


def test_an_unknown_thread_cannot_be_shown_or_sent_to(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld())

    with pytest.raises(ThreadNotFound) as shown:
        ide.show("nope")
    with pytest.raises(ThreadNotFound) as sent:
        ide.send("nope", "x")

    assert shown.value.thread_id == "nope"
    assert sent.value.thread_id == "nope"


def test_send_to_a_known_thread_returns_a_run_id(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld(shown=idle_thread_state()))

    receipt = ide.send(KNOWN_THREAD_ID, "continue")

    assert receipt.run_id != ""


def test_ping_succeeds_while_the_server_runs(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld())

    ide.ping(CHECKOUT)


def test_ping_with_the_server_down_is_unavailable(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld(is_server_down=True))

    with pytest.raises(AgentIDEUnavailable):
        ide.ping(CHECKOUT)


def test_ensure_project_is_safe_to_repeat(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld())

    ide.ensure_project(CHECKOUT)
    ide.ensure_project(CHECKOUT)


MCP_FIXTURES = T3_FIXTURES / "mcp"


@dataclass(frozen=True)
class MetadataWorld:
    is_thread_gone: bool = False


MetadataBuilder = Callable[[MetadataWorld], AgentIDE]


def fake_metadata_ide(world: MetadataWorld) -> FakeAgentIDE:
    ide = FakeAgentIDE()
    if world.is_thread_gone:
        ide.metadata_error = ThreadNotFound("thread rename", KNOWN_THREAD_ID)
    return ide


@pytest.fixture(params=["fake", "t3-http"])
def build_metadata_ide(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[MetadataBuilder]:
    if request.param == "fake":
        yield fake_metadata_ide
        return
    with ExitStack() as stack:

        def build(world: MetadataWorld) -> AgentIDE:
            reply_file = (
                "archive_unknown_thread_error.json"
                if world.is_thread_gone
                else "rename_response.json"
            )
            initialized = Reply(
                body=(MCP_FIXTURES / "initialize_response.json").read_text(encoding="utf-8"),
                headers={"mcp-session-id": "mcp-session-1"},
            )
            answer = Reply(body=(MCP_FIXTURES / reply_file).read_text(encoding="utf-8"))
            server = stack.enter_context(serve([initialized, answer]))
            token_file = tmp_path / "t3_mcp_token.json"
            token_file.write_text(
                json.dumps(
                    {
                        "access_token": "stored-token",
                        "expires_at": (datetime.now(UTC) + timedelta(days=20)).isoformat(),
                    }
                ),
                encoding="utf-8",
            )
            return T3Client(
                ("t3-unused",),
                env=stub_env(),
                timeout_seconds=5,
                server_url=server.base_url,
                token_file=token_file,
            )

        yield build


def test_rename_and_every_organize_action_succeed_on_a_known_thread(
    build_metadata_ide: MetadataBuilder,
) -> None:
    ide = build_metadata_ide(MetadataWorld())

    ide.rename_thread(KNOWN_THREAD_ID, "0001 implement · Sample task")
    for action in Organize:
        ide.organize_thread(KNOWN_THREAD_ID, action)

    assert ide.metadata_failure() is None


def test_renaming_or_archiving_a_gone_thread_is_thread_not_found(
    build_metadata_ide: MetadataBuilder,
) -> None:
    ide = build_metadata_ide(MetadataWorld(is_thread_gone=True))

    with pytest.raises(ThreadNotFound):
        ide.organize_thread(KNOWN_THREAD_ID, Organize.ARCHIVE)


def test_the_fake_records_renames_and_organize_calls_and_scripted_archive_failures() -> None:
    ide = FakeAgentIDE()
    ide.archive_error = ThreadNotFound("thread archive", "t1")

    ide.rename_thread("t1", "0001 done · x")
    ide.organize_thread("t1", Organize.SETTLE)
    with pytest.raises(ThreadNotFound):
        ide.organize_thread("t1", Organize.ARCHIVE)

    assert ide.renamed == [("t1", "0001 done · x")]
    assert ide.organized == [("t1", Organize.SETTLE), ("t1", Organize.ARCHIVE)]


def test_fakes_implement_the_ports_and_record_what_they_were_asked() -> None:
    ide: AgentIDE = FakeAgentIDE()
    shown = idle_thread_state()
    assert isinstance(ide, FakeAgentIDE)
    ide.states[shown.thread_id] = deque([shown])

    started = ide.start_thread(CHECKOUT, "go", SPEC)
    ide.send(shown.thread_id, "continue")

    assert ide.started == [StartedThread(CHECKOUT, "go", SPEC)]
    assert ide.sent == [SentMessage(shown.thread_id, "continue")]
    assert started.thread_id in ide.states


PROXY_VARIABLES = (
    "http_proxy",
    "HTTP_PROXY",
    "https_proxy",
    "HTTPS_PROXY",
    "all_proxy",
    "ALL_PROXY",
)
OPEN_PR_URL = "https://github.com/Konstantin-Babushkin/code-factory-smoke/pull/4"
CLOSED_PR_URL = "https://github.com/o/r/pull/6"
UNKNOWN_PR_URL = "https://github.com/o/r/pull/99"
VIEW_FIXTURES = {
    PrState.OPEN: "pr_view_open_draft.json",
    PrState.MERGED: "pr_view_merged.json",
    PrState.CLOSED: "pr_view_closed.json",
    PrState.CHANGES_REQUESTED: "pr_view_changes_requested.json",
}


def gh_fixture(name: str) -> str:
    return (GH_FIXTURES / name).read_text(encoding="utf-8")


@dataclass(frozen=True)
class KnownPr:
    url: str
    state: PrState


@dataclass(frozen=True)
class HostWorld:
    head_pr: KnownPr | None = None
    other_prs: tuple[KnownPr, ...] = ()


HostBuilder = Callable[[HostWorld], CodeHost]


def fake_host(world: HostWorld) -> FakeCodeHost:
    host = FakeCodeHost()
    known = [world.head_pr, *world.other_prs] if world.head_pr else list(world.other_prs)
    for pr in known:
        host.states[pr.url] = deque([pr.state])
    if world.head_pr is not None:
        host.prs[BRANCH] = PrRef(url=world.head_pr.url)
    return host


@pytest.fixture(params=["fake", "gh-stub"])
def build_host(request: pytest.FixtureRequest, tmp_path: Path) -> HostBuilder:
    if request.param == "fake":
        return fake_host

    def build(world: HostWorld) -> CodeHost:
        is_head_open = world.head_pr is not None and world.head_pr.state in (
            PrState.OPEN,
            PrState.CHANGES_REQUESTED,
        )
        listed = [{"url": world.head_pr.url}] if world.head_pr else []
        create = (
            Route("pr create *", stderr=gh_fixture("err_pr_exists.txt"), exit_code=1)
            if is_head_open
            else Route("pr create *", stdout=gh_fixture("pr_create_ok.txt"))
        )
        known = ([world.head_pr] if world.head_pr else []) + list(world.other_prs)
        views = [
            Route(f"pr view {pr.url} *", stdout=gh_fixture(VIEW_FIXTURES[pr.state])) for pr in known
        ]
        edits = [Route(f"pr edit {pr.url} *") for pr in known]
        merges = [
            route
            for pr in known
            if pr.state == PrState.OPEN
            for route in (
                Route(f"pr view {pr.url} --json=isDraft", stdout='{"isDraft":true}'),
                Route(f"pr ready {pr.url}"),
                Route(f"pr merge {pr.url} *"),
            )
        ]
        routes = [
            Route("pr list *", stdout=json.dumps(listed)),
            create,
            *merges,
            *views,
            *edits,
            Route("pr ready *", stderr=gh_fixture("err_pr_not_found.txt"), exit_code=1),
            Route("pr merge *", stderr=gh_fixture("err_pr_not_found.txt"), exit_code=1),
            Route("pr edit *", stderr=gh_fixture("err_pr_not_found.txt"), exit_code=1),
            Route("pr view *", stderr=gh_fixture("err_pr_not_found.txt"), exit_code=1),
        ]
        stub = make_dispatch_stub(tmp_path / "bin", "gh", routes)
        return GitHubClient(
            (str(stub.script),), checkout=tmp_path, env=stub_env(), timeout_seconds=5
        )

    return build


def create_pr(host: CodeHost) -> PrRef:
    return host.create_draft_pr(base="main", head=BRANCH, title=f"{BRANCH} x", body="b")


def test_a_head_without_a_pr_has_none_and_a_draft_pr_can_be_created(
    build_host: HostBuilder,
) -> None:
    host = build_host(HostWorld())

    assert host.find_pr(BRANCH) is None
    assert create_pr(host).url != ""


def test_an_open_pr_is_found_and_blocks_a_second_one(build_host: HostBuilder) -> None:
    host = build_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, PrState.OPEN)))

    assert host.find_pr(BRANCH) == PrRef(url=OPEN_PR_URL)
    with pytest.raises(PrAlreadyExists) as exists:
        create_pr(host)

    assert exists.value.url == OPEN_PR_URL


def test_a_closed_pr_does_not_block_a_new_one(build_host: HostBuilder) -> None:
    host = build_host(HostWorld(head_pr=KnownPr(CLOSED_PR_URL, PrState.CLOSED)))

    assert create_pr(host).url != CLOSED_PR_URL


@pytest.mark.parametrize("state", list(PrState))
def test_pr_state_reports_each_scripted_state(build_host: HostBuilder, state: PrState) -> None:
    host = build_host(HostWorld(other_prs=(KnownPr(OPEN_PR_URL, state),)))

    assert host.pr_state(OPEN_PR_URL) == state


def test_the_state_of_an_unknown_pr_is_an_error(build_host: HostBuilder) -> None:
    host = build_host(HostWorld())

    with pytest.raises(CodeHostError):
        host.pr_state(UNKNOWN_PR_URL)


def test_update_pr_body_of_an_open_pr_succeeds(build_host: HostBuilder) -> None:
    host = build_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, PrState.OPEN)))

    host.update_pr_body(OPEN_PR_URL, "new body")


def test_update_pr_body_of_an_unknown_pr_is_an_error(build_host: HostBuilder) -> None:
    host = build_host(HostWorld())

    with pytest.raises(CodeHostError):
        host.update_pr_body(UNKNOWN_PR_URL, "b")


def test_marking_an_open_pr_ready_succeeds(build_host: HostBuilder) -> None:
    host = build_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, PrState.OPEN)))

    host.mark_ready(OPEN_PR_URL)


def test_marking_an_unknown_pr_ready_raises_code_host_error(build_host: HostBuilder) -> None:
    host = build_host(HostWorld())

    with pytest.raises(CodeHostError):
        host.mark_ready(UNKNOWN_PR_URL)


def test_the_fake_records_each_ready_call() -> None:
    host = fake_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, PrState.OPEN)))

    host.mark_ready(OPEN_PR_URL)
    host.mark_ready(OPEN_PR_URL)

    assert host.readied == [OPEN_PR_URL, OPEN_PR_URL]


def test_the_fake_scripted_error_hits_the_next_ready_call_once() -> None:
    host = fake_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, PrState.OPEN)))
    host.error = CodeHostError("pr ready", "boom")

    with pytest.raises(CodeHostError):
        host.mark_ready(OPEN_PR_URL)
    host.mark_ready(OPEN_PR_URL)

    assert host.readied == [OPEN_PR_URL]


def test_merging_an_open_pr_succeeds(build_host: HostBuilder) -> None:
    host = build_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, PrState.OPEN)))

    host.merge_pr(OPEN_PR_URL)


def test_merging_an_unknown_pr_raises_code_host_error(build_host: HostBuilder) -> None:
    host = build_host(HostWorld())

    with pytest.raises(CodeHostError):
        host.merge_pr(UNKNOWN_PR_URL)


def test_the_fake_merge_marks_the_pr_merged_and_records_it() -> None:
    host = fake_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, PrState.OPEN)))

    host.merge_pr(OPEN_PR_URL)

    assert host.merged == [OPEN_PR_URL]
    assert host.pr_state(OPEN_PR_URL) == PrState.MERGED


@pytest.mark.parametrize("state", [PrState.MERGED, PrState.CLOSED])
def test_the_fake_refuses_to_merge_a_pr_that_is_not_open(state: PrState) -> None:
    host = fake_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, state)))

    with pytest.raises(CodeHostError):
        host.merge_pr(OPEN_PR_URL)

    assert host.merged == []


def test_the_fake_returns_scripted_checks_and_errors_on_an_unknown_pr() -> None:
    host = fake_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, PrState.OPEN)))
    scripted = [PrCheck(name="ci", state=CheckState.PASSED)]
    host.checks[OPEN_PR_URL] = scripted

    assert host.pr_checks(OPEN_PR_URL) == scripted
    with pytest.raises(CodeHostError):
        host.pr_checks(UNKNOWN_PR_URL)


def test_the_fake_scripted_error_hits_the_next_checks_or_merge_call_once() -> None:
    host = fake_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, PrState.OPEN)))
    host.error = CodeHostError("pr checks", "boom")

    with pytest.raises(CodeHostError):
        host.pr_checks(OPEN_PR_URL)
    host.error = CodeHostError("pr merge", "boom")
    with pytest.raises(CodeHostError):
        host.merge_pr(OPEN_PR_URL)
    host.merge_pr(OPEN_PR_URL)

    assert host.merged == [OPEN_PR_URL]


def test_the_fake_records_update_pr_body_calls() -> None:
    host = fake_host(HostWorld(head_pr=KnownPr(OPEN_PR_URL, PrState.OPEN)))

    host.update_pr_body(OPEN_PR_URL, "new body")

    assert host.updated_bodies == [(OPEN_PR_URL, "new body")]


def test_code_host_fake_implements_the_port_and_records_creations() -> None:
    host: CodeHost = FakeCodeHost()
    assert isinstance(host, FakeCodeHost)

    created = create_pr(host)

    assert host.created == [CreatedPr("main", BRANCH, f"{BRANCH} x", "b")]
    assert host.find_pr(BRANCH) == created
    assert host.pr_state(created.url) == PrState.OPEN


@dataclass(frozen=True)
class NotifierCase:
    notifier: Notifier
    delivered: Callable[[], list[str]]


NotifierBuilder = Callable[[bool], NotifierCase]


def plain_text(telegram_html: str) -> str:
    return html.unescape(re.sub(r"</?(?:b|code)>", "", telegram_html))


@pytest.fixture(params=["fake", "telegram-http"])
def build_notifier(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[NotifierBuilder]:
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    with ExitStack() as stack:

        def build_fake(is_rejected: bool) -> NotifierCase:
            fake = FakeNotifier(error=NotifierError("rejected") if is_rejected else None)
            return NotifierCase(fake, lambda: fake.sent)

        def build_real(is_rejected: bool) -> NotifierCase:
            reply = (
                Reply(status=401, body='{"ok": false, "description": "Unauthorized"}')
                if is_rejected
                else Reply()
            )
            server = stack.enter_context(serve([reply]))
            client = TelegramClient(
                token="123456:TOKEN",
                destination="-1001234",
                timeout_seconds=2,
                base_url=server.base_url,
            )
            return NotifierCase(
                client,
                lambda: [plain_text(json.loads(item.body)["text"]) for item in server.requests],
            )

        yield build_fake if request.param == "fake" else build_real


def test_a_message_is_delivered_exactly_once(build_notifier: NotifierBuilder) -> None:
    case = build_notifier(False)

    case.notifier.send("task T-0001 waiting")

    assert case.delivered() == ["task T-0001 waiting"]


def test_a_rejected_message_is_an_error_and_is_not_delivered(
    build_notifier: NotifierBuilder,
) -> None:
    case = build_notifier(True)

    with pytest.raises(NotifierError):
        case.notifier.send("task T-0001 waiting")


def test_notifier_fake_implements_the_port() -> None:
    notifier: Notifier = FakeNotifier()
    assert isinstance(notifier, FakeNotifier)

    notifier.send("hello")

    assert notifier.sent == ["hello"]


SOURCE_BRANCH = "cf/T-0001"
CONFLICTED_FILE = "a.txt"


class SourceWorld(StrEnum):
    BASE_MOVED = "base_moved"
    CONFLICTING = "conflicting"
    STALE_REMOTE = "stale_remote"
    BACKLOG = "backlog"


BACKLOG_FILES = {
    "docs/tech_debt/active/a.md": "# A\nSeverity: must\n",
    "docs/tech_debt/active/x/b.md": "# B\n",
    "docs/tech_debt/resolved/c.md": "# C\n",
    "docs/tech_debt/INDEX.md": "# Index\n",
}
BACKLOG_GLOB = "docs/tech_debt/active/**/*.md"


@dataclass(frozen=True)
class SourceCase:
    source_control: SourceControl
    worktree: Path


SourceBuilder = Callable[[SourceWorld], SourceCase]


def fake_source(world: SourceWorld) -> SourceCase:
    fake = FakeSourceControl()
    worktree = Path("/fake/worktree")
    match world:
        case SourceWorld.BASE_MOVED:
            pass
        case SourceWorld.CONFLICTING:
            fake.rebase_outcomes = deque([Conflict((CONFLICTED_FILE,))])
        case SourceWorld.STALE_REMOTE:
            fake.error = PushRejected(SOURCE_BRANCH, "stale info")
        case SourceWorld.BACKLOG:
            fake.files_at_ref = dict(BACKLOG_FILES)
    return SourceCase(fake, worktree)


@pytest.fixture(params=["fake", "git-repos"])
def build_source(request: pytest.FixtureRequest, tmp_path: Path) -> SourceBuilder:
    if request.param == "fake":
        return fake_source

    def build(world: SourceWorld) -> SourceCase:
        repos = make_repos(tmp_path)
        match world:
            case SourceWorld.BASE_MOVED:
                commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
                commit_file(repos.checkout, repos.env, "c.txt", "main\n", "feat: main work")
                publish_base(repos)
            case SourceWorld.CONFLICTING:
                make_conflict(repos)
                publish_base(repos)
            case SourceWorld.STALE_REMOTE:
                stale_remote(repos, tmp_path)
            case SourceWorld.BACKLOG:
                for name, text in BACKLOG_FILES.items():
                    (repos.checkout / name).parent.mkdir(parents=True, exist_ok=True)
                    commit_file(repos.checkout, repos.env, name, text, f"docs: {name}")
                publish_base(repos)
        client = GitClient(PROGRAM, env=repos.env, timeout_seconds=30)
        worktree = repos.checkout if world is SourceWorld.BACKLOG else repos.worktree
        return SourceCase(client, worktree)

    return build


def stale_remote(repos: Repos, tmp_path: Path) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
    GitClient(PROGRAM, env=repos.env, timeout_seconds=30).push(repos.worktree, SOURCE_BRANCH)
    other = tmp_path / "other"
    git(tmp_path, repos.env, "clone", "--branch", SOURCE_BRANCH, str(repos.origin), str(other))
    commit_file(other, repos.env, "x.txt", "someone else\n", "feat: someone else")
    git(other, repos.env, "push", "origin", SOURCE_BRANCH)
    git(repos.worktree, repos.env, "commit", "--amend", "--message", "feat: amended")


def test_source_control_fetches_a_base_and_rebases_cleanly(build_source: SourceBuilder) -> None:
    case = build_source(SourceWorld.BASE_MOVED)

    base_sha = case.source_control.fetch_base(case.worktree, "main")
    outcome = case.source_control.rebase(case.worktree, base_sha)

    assert base_sha != ""
    assert outcome == Clean()
    assert not case.source_control.rebase_in_progress(case.worktree)


def test_source_control_lists_backlog_files_by_glob_at_a_ref(build_source: SourceBuilder) -> None:
    case = build_source(SourceWorld.BACKLOG)
    sha = case.source_control.fetch_base(case.worktree, "main")

    listed = case.source_control.list_files_at_ref(case.worktree, sha, BACKLOG_GLOB)

    assert listed == ["docs/tech_debt/active/a.md", "docs/tech_debt/active/x/b.md"]


def test_source_control_reads_a_file_at_a_ref(build_source: SourceBuilder) -> None:
    case = build_source(SourceWorld.BACKLOG)
    sha = case.source_control.fetch_base(case.worktree, "main")

    text = case.source_control.read_file_at_ref(case.worktree, sha, "docs/tech_debt/active/a.md")

    assert text == BACKLOG_FILES["docs/tech_debt/active/a.md"]


def test_source_control_missing_file_at_a_ref_is_an_error(build_source: SourceBuilder) -> None:
    case = build_source(SourceWorld.BACKLOG)
    sha = case.source_control.fetch_base(case.worktree, "main")

    with pytest.raises(SourceControlError):
        case.source_control.read_file_at_ref(case.worktree, sha, "docs/tech_debt/active/gone.md")


def test_source_control_conflict_stays_in_progress_with_the_files(
    build_source: SourceBuilder,
) -> None:
    case = build_source(SourceWorld.CONFLICTING)

    base_sha = case.source_control.fetch_base(case.worktree, "main")
    outcome = case.source_control.rebase(case.worktree, base_sha)

    assert outcome == Conflict((CONFLICTED_FILE,))
    assert case.source_control.rebase_in_progress(case.worktree)


def test_source_control_abort_is_safe_to_repeat(build_source: SourceBuilder) -> None:
    case = build_source(SourceWorld.CONFLICTING)
    case.source_control.rebase(case.worktree, case.source_control.fetch_base(case.worktree, "main"))

    case.source_control.abort_rebase(case.worktree)
    case.source_control.abort_rebase(case.worktree)

    assert not case.source_control.rebase_in_progress(case.worktree)


def test_source_control_push_of_a_stale_lease_is_rejected(build_source: SourceBuilder) -> None:
    case = build_source(SourceWorld.STALE_REMOTE)

    with pytest.raises(PushRejected) as rejected:
        case.source_control.push(case.worktree, SOURCE_BRANCH)

    assert rejected.value.branch == SOURCE_BRANCH


def test_source_control_refuses_an_option_like_base_for_a_diff(
    build_source: SourceBuilder,
) -> None:
    case = build_source(SourceWorld.BASE_MOVED)

    with pytest.raises(SourceControlError):
        case.source_control.diff_stat(case.worktree, "--output=x")


def test_source_control_refuses_an_option_like_base_for_changed_files(
    build_source: SourceBuilder,
) -> None:
    case = build_source(SourceWorld.BASE_MOVED)

    with pytest.raises(SourceControlError):
        case.source_control.changed_files(case.worktree, "--output=x")


def test_source_control_fake_records_fetches_and_tracks_the_rebase_state() -> None:
    fake = FakeSourceControl(rebase_outcomes=deque([Conflict(("a.py",))]))
    source_control: SourceControl = fake
    worktree = Path("/fake/worktree")

    fetched = source_control.fetch_base(worktree, "main")
    source_control.rebase(worktree, fetched)

    assert fake.fetched == [(worktree, "main")]
    assert fetched == fake.fetched_sha
    assert fake.in_progress
