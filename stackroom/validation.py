from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit


ALLOWED_GIT_HOSTS = frozenset({
    "github.com",
    "gitlab.com",
    "bitbucket.org",
    "codeberg.org",
})


def parse_git_repository_url(raw: str) -> tuple[str, str] | None:
    """Validate a public Git hosting URL and return its canonical URL and repo name."""
    value = raw.strip()
    if not value or len(value) > 500 or re.search(r"\s", value):
        return None

    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme.lower() != "https"
            or host not in ALLOWED_GIT_HOSTS
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.port not in (None, 443)
        ):
            return None
    except ValueError:
        return None

    segments = [segment for segment in parsed.path.split("/") if segment]
    if len(segments) < 2:
        return None
    if host != "gitlab.com" and len(segments) != 2:
        return None
    if any(segment in {".", ".."} for segment in segments):
        return None

    repository = segments[-1]
    if repository.endswith(".git"):
        repository = repository[:-4]
    if not repository or repository in {".", ".."}:
        return None

    canonical_path = "/" + "/".join(segments[:-1] + [repository])
    canonical_url = urlunsplit(("https", host, canonical_path, "", ""))
    return canonical_url, repository[:100]
