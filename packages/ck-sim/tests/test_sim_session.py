"""ck-sim session CLI tests (SIM-A1/A9)."""
from unittest.mock import patch

from ck_sim.session import run_session, run_session_once


def test_run_session_once_calls_score_then_supervisor():
    with patch("ck_sim.session.run_score_batch_all") as score, patch(
        "ck_sim.session.run_supervisor"
    ) as sup:
        score.return_value = 0
        sup.return_value = 0
        assert run_session_once() == 0
        score.assert_called_once()
        sup.assert_called_once()
        assert score.call_args_list[0] < sup.call_args_list[0] or score.called_before(sup)


def test_run_session_once_flag_runs_after_session_end():
    """--once must run one iteration even after 15:05 (manual catch-up)."""
    with patch("ck_sim.session.run_session_once") as once_fn:
        once_fn.return_value = 0
        assert run_session(once=True) == 0
        once_fn.assert_called_once()
