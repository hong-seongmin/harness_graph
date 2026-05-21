from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.schemas.repos import RepoCreate
from harnessgraph.db import Repo

_HTTPS_GITHUB_RE = re.compile(r"^https://github\.com/(?P<owner>[^/\s]+)/(?P<repo>[^/\s]+?)(?:\.git)?/?$")
_SSH_GITHUB_RE = re.compile(r"^git@github\.com:(?P<owner>[^/\s]+)/(?P<repo>[^/\s]+?)(?:\.git)?$")


class RepoRegistrationError(Exception):
    """Base error for repository registration failures."""


class RepoValidationError(RepoRegistrationError):
    """Raised when registration input cannot be normalized."""


class RepoConflictError(RepoRegistrationError):
    """Raised when a target path already contains incompatible content."""


class RepoCloneError(RepoRegistrationError):
    """Raised when a managed clone cannot be created."""


class GitHubRepository:
    def __init__(self, owner: str, name: str) -> None:
        self.owner = owner
        self.name = name

    @property
    def clone_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.name}.git"


@dataclass(frozen=True)
class NormalizedRepoRegistration:
    repo_id: str
    display_name: str
    local_path: str
    upstream_url: str | None


async def create_repo(session: AsyncSession, request: RepoCreate, *, settings: Settings) -> Repo:
    normalized = _normalize_repo_registration(request, settings)
    if await session.get(Repo, normalized.repo_id) is not None:
        raise RepoConflictError("Repository already exists.")
    await _prepare_local_path(
        Path(normalized.local_path),
        normalized.upstream_url,
        explicit_path=request.local_path is not None,
    )
    repo = Repo(
        repo_id=normalized.repo_id,
        display_name=normalized.display_name,
        local_path=normalized.local_path,
        upstream_url=normalized.upstream_url,
        read_only=True,
    )
    session.add(repo)
    await session.commit()
    await session.refresh(repo)
    return repo


async def list_repos(session: AsyncSession) -> list[Repo]:
    result = await session.scalars(select(Repo).order_by(Repo.repo_id))
    return list(result)


async def get_repo(session: AsyncSession, repo_id: str) -> Repo | None:
    return await session.get(Repo, repo_id)


def _normalize_repo_registration(request: RepoCreate, settings: Settings) -> NormalizedRepoRegistration:
    github_repo = _parse_github_url(request.upstream_url) if request.upstream_url else None
    if request.upstream_url and github_repo is None and request.local_path is None:
        raise RepoValidationError("upstream_url must be a GitHub repository URL.")

    repo_id = _slugify_repo_id(request.repo_id or (github_repo.name if github_repo else None))
    if not repo_id:
        raise RepoValidationError("repo_id is required when no GitHub URL is provided.")

    display_name = request.display_name or _display_name_from_repo_id(repo_id)
    upstream_url = github_repo.clone_url if github_repo else request.upstream_url
    local_path = _target_path(request.local_path, settings.repo_cache_root, repo_id)

    return NormalizedRepoRegistration(
        repo_id=repo_id,
        display_name=display_name,
        local_path=str(local_path),
        upstream_url=upstream_url,
    )


async def _prepare_local_path(local_path: Path, upstream_url: str | None, *, explicit_path: bool) -> None:
    if local_path.exists():
        if not local_path.is_dir():
            raise RepoConflictError(f"Repository path is not a directory: {local_path}")
        origin = await asyncio.to_thread(_git_origin_url, local_path)
        if origin and upstream_url and _canonical_origin(origin) != _canonical_origin(upstream_url):
            raise RepoConflictError(
                f"Repository path already points to a different origin: {origin}"
            )
        if origin is None and upstream_url and not explicit_path:
            raise RepoConflictError(f"Managed clone path already exists and is not a git repository: {local_path}")
        return

    if upstream_url is None:
        raise RepoValidationError(f"Repository path does not exist: {local_path}")

    local_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        await asyncio.to_thread(_clone_repo, upstream_url, local_path)
    except Exception as exc:
        if local_path.exists():
            shutil.rmtree(local_path, ignore_errors=True)
        if isinstance(exc, RepoCloneError):
            raise
        raise RepoCloneError(f"Failed to clone repository: {exc}") from exc


def _target_path(local_path: str | None, repo_cache_root: Path, repo_id: str) -> Path:
    if local_path:
        return Path(local_path).expanduser().resolve()
    return (repo_cache_root.expanduser() / repo_id).resolve()


def _parse_github_url(value: str | None) -> GitHubRepository | None:
    if value is None:
        return None
    stripped = value.strip()
    match = _HTTPS_GITHUB_RE.match(stripped) or _SSH_GITHUB_RE.match(stripped)
    if not match:
        return None
    owner = match.group("owner")
    repo = match.group("repo")
    if not owner or not repo:
        return None
    return GitHubRepository(owner=owner, name=repo.removesuffix(".git"))


def _slugify_repo_id(value: str | None) -> str:
    if not value:
        return ""
    slug = re.sub(r"[^a-z0-9._-]+", "-", value.strip().lower())
    slug = re.sub(r"-+", "-", slug).strip("-._")
    return slug[:128]


def _display_name_from_repo_id(repo_id: str) -> str:
    return " ".join(part.capitalize() for part in re.split(r"[-_.]+", repo_id) if part) or repo_id


def _canonical_origin(value: str) -> str:
    parsed = _parse_github_url(value)
    return parsed.clone_url if parsed else value.strip().removesuffix("/")


def _git_origin_url(path: Path) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(path), "config", "--get", "remote.origin.url"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None
    origin = result.stdout.strip()
    return origin or None


def _clone_repo(upstream_url: str, local_path: Path) -> None:
    result = subprocess.run(
        ["git", "clone", upstream_url, str(local_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "git clone failed").strip()
        raise RepoCloneError(detail)
