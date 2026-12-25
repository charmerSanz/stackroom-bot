from __future__ import annotations


def test_command_extensions_import() -> None:
    from stackroom.cogs.general import General
    from stackroom.cogs.leveling import Leveling
    from stackroom.cogs.projects import Projects
    from stackroom.cogs.server import ServerSetup

    assert General.__name__ == "General"
    assert Leveling.__name__ == "Leveling"
    assert Projects.__name__ == "Projects"
    assert ServerSetup.__name__ == "ServerSetup"



def test_project_message_nonces_are_stable_and_purpose_specific() -> None:
    from stackroom.cogs.projects import _message_nonce

    submission_id = "1fb6b0a4fd714e1f8e12a25b6408d079"
    review_nonce = _message_nonce(submission_id, "review")
    showcase_nonce = _message_nonce(submission_id, "showcase")

    assert review_nonce == _message_nonce(submission_id, "review")
    assert showcase_nonce == _message_nonce(submission_id, "showcase")
    assert review_nonce != showcase_nonce
    assert 0 <= review_nonce < 2**64
    assert 0 <= showcase_nonce < 2**64
