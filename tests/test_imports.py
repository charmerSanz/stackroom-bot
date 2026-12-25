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



def test_readme_excerpt_extracts_real_intro_and_drops_badges() -> None:
    from stackroom.readme_preview import extract_readme_excerpt

    readme = """# Example Project

    [![Build](https://example.com/build.svg)](https://example.com)

    A small command-line toolkit for organizing developer projects and automating common tasks.

    ## Installation

    ```bash
    pip install example
    ```
    """
    excerpt = extract_readme_excerpt(readme)

    assert excerpt is not None
    assert "A small command-line toolkit" in excerpt
    assert "https://example.com/build.svg" not in excerpt
    assert "pip install example" not in excerpt


def test_empty_readme_has_no_excerpt() -> None:
    from stackroom.readme_preview import extract_readme_excerpt

    assert extract_readme_excerpt("") is None
    assert extract_readme_excerpt("# Project\n\n![logo](https://example.com/logo.png)") is None


def test_showcase_embed_includes_readme_excerpt() -> None:
    from stackroom.cogs.projects import _showcase_embed

    row = {
        "repo": "example-project",
        "url": "https://github.com/example/example-project",
        "user_id": 123,
        "created_at": "2026-12-25T00:00:00+00:00",
    }
    embed = _showcase_embed(
        row, reviewer_id=456,
        readme_excerpt="A small, well-documented example project.",
    )

    field = next((item for item in embed.fields if item.name == "From README.md"), None)
    assert field is not None
    assert field.value == "A small, well-documented example project."
