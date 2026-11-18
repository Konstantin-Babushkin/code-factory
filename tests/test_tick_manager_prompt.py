from pathlib import Path

from tick_harness import Rig, rig_for

from code_factory.models import ManagerConfig, ManagerMode, VerifierConfig

GATED_STAGE = "discuss"


def dispatched_message(rig: Rig) -> str:
    rig.seed(GATED_STAGE)
    rig.tick()
    (sent,) = rig.ide.sent
    return sent.message


def yolo_rig(tmp_path: Path, mode: ManagerMode | None) -> Rig:
    rig = rig_for(tmp_path)
    manager = None if mode is None else ManagerConfig(mode=mode)
    rig.configure(
        yolo=True, verifier=VerifierConfig(provider="codex", model="gpt-5"), manager=manager
    )
    return rig


def test_dispatching_a_gated_stage_in_autonomous_mode_sends_no_button_question(
    tmp_path: Path,
) -> None:
    message = dispatched_message(yolo_rig(tmp_path, ManagerMode.AUTONOMOUS))

    assert "Ask with the AskUserQuestion tool" not in message
    assert "Never use the AskUserQuestion tool and never wait for a person" in message
    assert '"Approve discuss?"' not in message
    assert "`gate_note`" in message
    assert "End your turn once the report command succeeds" in message


def test_dispatching_a_gated_stage_in_shadow_mode_still_asks_with_buttons(
    tmp_path: Path,
) -> None:
    shadow = dispatched_message(yolo_rig(tmp_path / "shadow", ManagerMode.SHADOW))
    without_manager = dispatched_message(yolo_rig(tmp_path / "plain", None))

    assert "AskUserQuestion" in shadow
    assert '"Approve discuss?"' in shadow
    assert shadow == without_manager
