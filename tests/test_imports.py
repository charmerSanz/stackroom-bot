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
