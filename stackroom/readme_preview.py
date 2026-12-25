from __future__ import annotations

import base64
import binascii
import html
import json
import logging
import re
from urllib.parse import quote, urlsplit

import aiohttp

log = logging.getLogger("stackroom.readme")

MAX_README_BYTES = 96 * 1024
MAX_EXCERPT_LENGTH = 700
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=9, connect=3, sock_read=5)
USER_AGENT = "StackroomBot/1.0 (public repository README preview)"


def extract_readme_excerpt(markdown: str, limit: int = MAX_EXCERPT_LENGTH) -> str | None:
    """Extract a short plain-text introduction without executing or rendering README HTML."""
    if not markdown:
        return None

    value = markdown.replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"<!--.*?-->", " ", value, flags=re.DOTALL)
    value = re.sub(r"(?is)<(script|style).*?>.*?</\\1>", " ", value)
    value = re.sub(r"(?is)<[^>]+>", " ", value)

    output: list[str] = []
    in_code = False
    fence = chr(96) * 3
    for raw_line in value.splitlines():
        line = raw_line.strip()
        if line.startswith(fence) or line.startswith("~~~"):
            in_code = not in_code
            continue
        if in_code or not line:
            continue
        if re.fullmatch(r"[-*_]{3,}", line):
            continue
        if line.startswith("![") or line.startswith("<img"):
            continue

        line = re.sub(r"!\\[([^\\]]*)\\]\\([^)]*\\)", r"\\1", line)
        line = re.sub(r"\\[([^\\]]+)\\]\\([^)]*\\)", r"\\1", line)
        line = re.sub(r"<https?://[^>]+>", " ", line)
        line = re.sub(r"^#{1,6}\\s*", "", line)
        line = re.sub(r"^>\\s?", "", line)
        line = re.sub(r"^[-*+]\\s+", "", line)
        line = re.sub(r"^\\d+[.)]\\s+", "", line)
        line = line.replace(chr(96), "")
        line = re.sub(r"[*_~]", "", line)
        line = html.unescape(line)
        line = re.sub(r"\\s+", " ", line).strip(" |:-\\t")

        if not line or line.startswith("|") or line.count("|") >= 2:
            continue
        if len(line) < 24 and re.search(r"\\b(license|build|version|status)\\b", line, re.I):
            continue

        output.append(line)
        if len(" ".join(output)) >= limit:
            break

    excerpt = re.sub(r"\\s+", " ", " ".join(output)).strip()
    if not excerpt:
        return None
    if len(excerpt) > limit:
        excerpt = excerpt[: limit - 1].rsplit(" ", 1)[0].rstrip(" .,:;") + "…"
    return excerpt or None


async def _read_limited(response: aiohttp.ClientResponse) -> bytes | None:
    if response.status != 200:
        return None
    if response.content_length is not None and response.content_length > MAX_README_BYTES:
        return None
    body = await response.content.read(MAX_README_BYTES + 1)
    if len(body) > MAX_README_BYTES:
        return None
    return body


async def _json_from_bytes(body: bytes) -> dict:
    value = json.loads(body.decode("utf-8-sig"))
    return value if isinstance(value, dict) else {}


async def fetch_readme_markdown(repository_url: str) -> str | None:
    """Fetch README.md from supported public Git hosts using fixed API hosts."""
    parsed = urlsplit(repository_url)
    host = (parsed.hostname or "").lower()
    segments = [part for part in parsed.path.split("/") if part]
    if parsed.scheme != "https" or len(segments) < 2:
        return None

    owner_or_workspace = segments[0]
    repository = segments[1].removesuffix(".git")
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github.raw+json"}

    try:
        async with aiohttp.ClientSession(timeout=REQUEST_TIMEOUT, headers=headers) as session:
            if host == "github.com":
                api_url = (
                    f"https://api.github.com/repos/{quote(owner_or_workspace, safe='')}/"
                    f"{quote(repository, safe='')}/readme"
                )
                async with session.get(api_url, allow_redirects=False) as response:
                    body = await _read_limited(response)
                    return body.decode("utf-8-sig", errors="replace") if body else None

            if host == "gitlab.com":
                project_path = quote("/".join(segments[:2]), safe="")
                api_url = (
                    f"https://gitlab.com/api/v4/projects/{project_path}/"
                    "repository/files/README.md/raw?ref=HEAD"
                )
                async with session.get(api_url, allow_redirects=False) as response:
                    body = await _read_limited(response)
                    return body.decode("utf-8-sig", errors="replace") if body else None

            if host == "bitbucket.org":
                workspace = quote(owner_or_workspace, safe="")
                slug = quote(repository, safe="")
                repo_api = f"https://api.bitbucket.org/2.0/repositories/{workspace}/{slug}"
                async with session.get(
                    repo_api, headers={"Accept": "application/json"}, allow_redirects=False
                ) as response:
                    repo_body = await _read_limited(response)
                    if repo_body is None:
                        return None
                    repo_data = await _json_from_bytes(repo_body)
                branch = (repo_data.get("mainbranch") or {}).get("name")
                if not isinstance(branch, str) or not branch:
                    return None
                encoded_branch = quote(branch, safe="")
                for filename in ("README.md", "readme.md"):
                    raw_url = (
                        f"https://api.bitbucket.org/2.0/repositories/{workspace}/{slug}/"
                        f"src/{encoded_branch}/{filename}"
                    )
                    async with session.get(
                        raw_url, headers={"Accept": "text/plain"}, allow_redirects=False
                    ) as response:
                        body = await _read_limited(response)
                        if body is not None:
                            return body.decode("utf-8-sig", errors="replace")
                return None

            if host == "codeberg.org":
                owner = quote(owner_or_workspace, safe="")
                slug = quote(repository, safe="")
                for filename in ("README.md", "readme.md"):
                    api_url = (
                        f"https://codeberg.org/api/v1/repos/{owner}/{slug}/contents/{filename}"
                    )
                    async with session.get(
                        api_url, headers={"Accept": "application/json"}, allow_redirects=False
                    ) as response:
                        body = await _read_limited(response)
                        if body is None:
                            continue
                    data = await _json_from_bytes(body)
                    encoded = data.get("content")
                    if not isinstance(encoded, str):
                        continue
                    try:
                        decoded = base64.b64decode(encoded, validate=False)
                    except (ValueError, binascii.Error):
                        continue
                    if len(decoded) <= MAX_README_BYTES:
                        return decoded.decode("utf-8-sig", errors="replace")
                return None

    except (aiohttp.ClientError, TimeoutError, UnicodeError, ValueError):
        log.info("README preview unavailable for %s", repository_url, exc_info=True)
    except Exception:
        log.exception("Unexpected error while retrieving README for %s", repository_url)
    return None


async def get_readme_excerpt(repository_url: str) -> str | None:
    markdown = await fetch_readme_markdown(repository_url)
    return extract_readme_excerpt(markdown) if markdown is not None else None
