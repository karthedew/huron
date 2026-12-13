"""The CLI's private state: tokens and working copies under ``$XDG_STATE_HOME/huron``."""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from huron.applications.cli.errors import CliError, ExitCode

__all__ = ["MetadataDraft", "StateDir", "Tokens", "WorkingCopy", "state_root"]


@dataclass(frozen=True, slots=True)
class Tokens:
    """The Huron token and what is needed to renew it."""

    huron_token: str
    expires_at: float
    subject: str
    refresh_token: str | None = None


@dataclass(frozen=True, slots=True)
class WorkingCopy:
    """A selected collection and its last locally recorded revision."""

    collection_id: str
    identifier: str
    version: int


@dataclass(frozen=True, slots=True)
class MetadataDraft:
    """One atomic local edit, including the snapshot the author actually saw."""

    collection_id: str
    version: int | None
    original: dict[str, Any]
    document: dict[str, Any]


class StateDir:
    """Reads and writes the state directory; created with mode 0700."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def ensure(self) -> Path:
        """Create the directory if needed."""
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        return self.root

    def read_tokens(self) -> Tokens | None:
        """The stored tokens; refused when the file is readable by others."""
        path = self.root / "tokens.json"
        if not path.exists():
            return None
        info = path.stat()
        if stat.S_IMODE(info.st_mode) & 0o077 or info.st_uid != os.getuid():
            raise CliError(
                f"you must own {path}, and its mode must be 0600",
                ExitCode.NOT_LOGGED_IN,
                hint=f"run `chmod 600 {path}`, or run `datalake login`",
            )
        return Tokens(**json.loads(path.read_text()))

    def write_tokens(self, tokens: Tokens) -> None:
        """Store tokens with mode 0600."""
        self._write(self.ensure() / "tokens.json", asdict(tokens))

    def delete_tokens(self) -> bool:
        """Forget the tokens; returns whether any were stored."""
        path = self.root / "tokens.json"
        if path.exists():
            path.unlink()
            return True
        return False

    def collection_dir(self, collection_id: str) -> Path:
        """The directory of one working copy."""
        return self.ensure() / "collections" / collection_id

    def read_copy(self, collection_id: str) -> WorkingCopy | None:
        """A working copy, if checked out."""
        data = self._read(self.collection_dir(collection_id) / "copy.json")
        if data is None:
            return None
        data.pop("path", None)  # Older clients stored a path on the share.
        return WorkingCopy(**data)

    def write_copy(self, copy: WorkingCopy) -> None:
        """Record a working copy."""
        self._write(self.collection_dir(copy.collection_id) / "copy.json", asdict(copy))

    def read_draft(self, collection_id: str) -> dict[str, Any] | None:
        """The local metadata draft of a working copy."""
        draft = self.read_edit(collection_id)
        return None if draft is None else draft.document

    def read_edit(self, collection_id: str) -> MetadataDraft | None:
        """Keep old unversioned documents readable, even if they contain envelope keys."""
        directory = self.collection_dir(collection_id)
        stored = self._read(directory / "metadata.edit.json")
        if stored is not None:
            draft = MetadataDraft(**stored)
            if draft.collection_id != collection_id:
                raise CliError("the draft belongs to another collection", ExitCode.CONFLICT)
            return draft
        legacy = self._read(directory / "metadata.draft.json")
        return None if legacy is None else MetadataDraft(collection_id, None, {}, legacy)

    def write_edit(self, draft: MetadataDraft) -> None:
        """Save the original revision and draft together."""
        directory = self.collection_dir(draft.collection_id)
        self._write(directory / "metadata.edit.json", asdict(draft))
        (directory / "metadata.draft.json").unlink(missing_ok=True)

    def write_draft(self, collection_id: str, document: dict[str, Any]) -> None:
        """Store a local metadata draft."""
        self.write_edit(MetadataDraft(collection_id, None, {}, document))

    def delete_draft(self, collection_id: str) -> None:
        """Forget the local metadata draft."""
        directory = self.collection_dir(collection_id)
        (directory / "metadata.draft.json").unlink(missing_ok=True)
        (directory / "metadata.edit.json").unlink(missing_ok=True)

    def _read(self, path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        data: dict[str, Any] = json.loads(path.read_text())
        return data

    def _write(self, path: Path, data: Mapping[str, Any]) -> None:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        part = path.with_name(path.name + ".tmp")
        descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
        os.replace(part, path)


def state_root(environ: Mapping[str, str]) -> Path:
    """``$XDG_STATE_HOME/huron``."""
    base = environ.get("XDG_STATE_HOME") or str(
        Path(environ.get("HOME", "~")).expanduser() / ".local" / "state"
    )
    return Path(base) / "huron"
