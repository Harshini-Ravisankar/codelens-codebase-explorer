"""Typed data returned by GitHub repository ingestion."""

from pydantic import BaseModel, ConfigDict, Field


class RepositoryCoordinates(BaseModel):
    """Canonical owner and repository name parsed from a public GitHub URL."""

    model_config = ConfigDict(frozen=True)

    owner: str = Field(min_length=1, max_length=39)
    name: str = Field(min_length=1, max_length=100)


class RepositoryMetadata(BaseModel):
    """Public metadata needed to identify a repository snapshot."""

    owner: str
    name: str
    full_name: str
    default_branch: str
    is_private: bool
    description: str | None = None


class RepositoryFile(BaseModel):
    """Text content for one supported repository file."""

    relative_path: str
    extension: str
    size: int = Field(ge=0)
    content: str


class RepositorySnapshot(BaseModel):
    """Files retrieved from one immutable commit of a GitHub repository."""

    repository: RepositoryMetadata
    commit_sha: str = Field(pattern=r"^[0-9a-fA-F]{40,64}$")
    files: list[RepositoryFile]
