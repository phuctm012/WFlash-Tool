"""Project profile: the GitLab project, the build variants and the firmware parts (one row each)."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from wflash.core.errors import ProfileError
from wflash.core.logging_setup import get_logger

log = get_logger("profile")


PartRole = Literal["ffi", "cal", "bm", "fbl", "hps"]
JobFrom = Literal["ffi_job", "elf_job", "bm_job"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GitLabSpec(_Strict):
    project: str = Field(min_length=1)
    url: str | None = None  # default GitLab URL, may include the group of the projects


class BuildSpec(_Strict):
    """Which CI jobs make up one build configuration of the application."""

    name: str = Field(min_length=1)
    ffi_job: str = Field(min_length=1)
    elf_job: str = Field(min_length=1)
    bm_job: str = Field(min_length=1)


class SymbolSpec(_Strict):
    """The symbol (.elf) file of a part; with no job it comes from the part's program artifact."""

    pattern: str = Field(min_length=1)
    job: str | None = None
    job_from: JobFrom | None = None
    label: str | None = None


class PartSpec(_Strict):
    """One firmware part (one row of the table): its program file and optional symbol file."""

    role: PartRole
    label: str | None = None
    project: str | None = None
    job: str | None = None
    job_from: JobFrom | None = None
    program: str = Field(min_length=1)
    offset: int = Field(0, ge=0)
    symbol: SymbolSpec | None = None

    @property
    def display_label(self) -> str:
        return self.label or self.role.upper()

    @property
    def symbol_label(self) -> str:
        return (self.symbol.label if self.symbol else None) or self.display_label

    def _resolve(self, job: str | None, job_from: str | None, build: "BuildSpec | None") -> str | None:
        if job:
            return job
        if job_from is None:
            return None
        if build is None:
            raise ProfileError(
                f"{self.display_label} needs a build variant",
                hint="Choose the build variant in the FFI Choose… popup.",
            )
        return getattr(build, job_from)

    def program_job(self, build: "BuildSpec | None") -> str:
        return self._resolve(self.job, self.job_from, build) or ""

    def symbol_job(self, build: "BuildSpec | None") -> str | None:
        if self.symbol is None:
            return None
        return self._resolve(self.symbol.job, self.symbol.job_from, build) or self.program_job(build)

    def artifacts(self, build: "BuildSpec | None") -> list[tuple[str, str]]:
        program_job = self.program_job(build)
        result = [("program", program_job)]
        symbol_job = self.symbol_job(build)
        if symbol_job is not None and symbol_job != program_job:
            result.append(("symbol", symbol_job))
        return result


class PostFlash(_Strict):
    reset: bool = True
    run: bool = False


class Timeouts(_Strict):
    download_s: int = Field(default=600, gt=0)


class Profile(_Strict):
    name: str = Field(min_length=1)
    gitlab: GitLabSpec
    builds: list[BuildSpec] = Field(default_factory=list)
    symbol_app: str = "App_M7"
    parts: list[PartSpec] = Field(min_length=1)
    post_flash: PostFlash = Field(default_factory=PostFlash)
    timeouts: Timeouts = Field(default_factory=Timeouts)

    @model_validator(mode="after")
    def _consistent_parts(self) -> "Profile":
        roles = [p.role for p in self.parts]
        dupes = sorted({r for r in roles if roles.count(r) > 1})
        if dupes:
            raise ValueError(f"Duplicate part role: {', '.join(dupes)}")
        if roles.count("cal") != 1:
            raise ValueError("Parts need exactly one cal")
        for part in self.parts:
            if part.role == "cal":
                if part.project or part.job or part.job_from or part.symbol:
                    raise ValueError("The cal part has no project, job, job_from or symbol")
                continue
            if not part.project:
                raise ValueError(f"Part {part.role} needs a project")
            if (part.job is None) == (part.job_from is None):
                raise ValueError(f"Part {part.role} needs exactly one of job or job_from")
            if part.symbol and part.symbol.job and part.symbol.job_from:
                raise ValueError(f"Part {part.role} symbol takes only one of job or job_from")
            uses_from = part.job_from or (part.symbol.job_from if part.symbol else None)
            if uses_from and not self.builds:
                raise ValueError(f"Part {part.role} uses job_from, so the profile needs builds")
        return self

    def part(self, role: str) -> PartSpec | None:
        for part in self.parts:
            if part.role == role:
                return part
        return None

    def build(self, name: str) -> BuildSpec:
        for build in self.builds:
            if build.name == name:
                return build
        raise ProfileError(f"Unknown build '{name}' in profile {self.name}")


# Top-level keys of the profile format before the part rows (2026-12-21).
OLD_FORMAT_KEYS = frozenset({"targets", "sources", "programs", "applications", "winidea_entry"})


def load_profile(path: Path) -> Profile:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError) as exc:
        raise ProfileError(f"Cannot read profile {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ProfileError(f"Invalid YAML in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ProfileError(f"Profile {path} must be a mapping at the top level")
    old = sorted(OLD_FORMAT_KEYS & data.keys())
    if old:
        log.warning("Profile %s uses keys of the old format: %s", path, ", ".join(old))
        raise ProfileError("This profile uses the format from before 2026-12-21.",
                           hint="Rewrite it with a parts: block; see profiles/suz05.yaml.")
    try:
        return Profile.model_validate(data)
    except ValidationError as exc:
        raise ProfileError(f"Invalid profile {path}:\n{exc}") from exc


def list_profiles(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted([*directory.glob("*.yaml"), *directory.glob("*.yml")], key=lambda p: p.name)
