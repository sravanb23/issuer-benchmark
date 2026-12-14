"""Raw-file cache, refresh policy and run manifest.

Why vintages. FFIEC regenerates the CDR bulk files to pick up amended filings (the Call
Report bulk file for 2025-12-31 retrieved on 2026-12-14 says it reflects CDR "as of
2026-11-14"). The same report date can therefore yield different numbers later. A cached
file is identified by (source, report date, retrieval time), never by report date alone,
and every load reports which vintage it used.

Layout (under ``data/raw/``, which git ignores)::

    <source>/<report date YYYY-MM-DD>/<retrieved YYYYMMDDTHHMMSSZ>/<filename>
    <source>/<report date YYYY-MM-DD>/<retrieved YYYYMMDDTHHMMSSZ>/vintage.json

Staleness is explicit. ``RefreshPolicy.max_age`` says how old a vintage may be; a
stale vintage is re-fetched when the network is allowed, and otherwise raises
``StaleVintageError`` unless the caller set ``accept_stale``. In that case the
vintage is still flagged stale in the manifest. Nothing is assumed immutable.

This module never opens a socket itself. Fetching goes through a caller-supplied
``Fetcher``, so tests use the cache with no network at all.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from issuer_benchmark.schema.keys import parse_report_date

__all__ = [
    "DEFAULT_RAW_DIR",
    "Cache",
    "CacheMissError",
    "FetchResult",
    "Fetcher",
    "RefreshPolicy",
    "RunManifest",
    "StaleVintageError",
    "Vintage",
]

DEFAULT_RAW_DIR = Path("data") / "raw"
_STAMP = "%Y%m%dT%H%M%SZ"
_META = "vintage.json"


class CacheMissError(LookupError):
    """No vintage is cached and the policy does not allow fetching one."""


class StaleVintageError(RuntimeError):
    """The newest cached vintage is older than the policy allows and may not be refreshed."""


@dataclass(frozen=True)
class FetchResult:
    content: bytes
    filename: str
    origin: str  # URL, or "manual:<description>" for a file a person downloaded


Fetcher = Callable[[], FetchResult]


@dataclass(frozen=True)
class RefreshPolicy:
    """How old a cached vintage may be, and whether the network may be used to replace it.

    ``max_age`` defaults to 30 days because CDR bulk files are regenerated monthly.
    """

    max_age: timedelta = timedelta(days=30)
    allow_network: bool = True
    accept_stale: bool = False

    @classmethod
    def offline(cls, *, accept_stale: bool = False) -> RefreshPolicy:
        return cls(allow_network=False, accept_stale=accept_stale)


@dataclass(frozen=True)
class Vintage:
    """One retrieved copy of one source file for one report date."""

    source: str
    report_date: str  # YYYY-MM-DD
    retrieved_at: str  # ISO-8601, UTC
    origin: str
    filename: str
    sha256: str
    size: int
    path: str  # absolute path of the cached file

    @property
    def retrieved(self) -> datetime:
        return datetime.fromisoformat(self.retrieved_at)

    def age(self, now: datetime) -> timedelta:
        return now - self.retrieved

    def is_stale(self, policy: RefreshPolicy, now: datetime) -> bool:
        return self.age(now) > policy.max_age


@dataclass
class RunManifest:
    """Which vintage of each source a run used. M10's reproducibility claim rests on it."""

    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    entries: list[dict[str, object]] = field(default_factory=list)

    def record(self, vintage: Vintage, *, stale: bool, note: str = "") -> None:
        entry: dict[str, object] = asdict(vintage)
        entry["stale_when_used"] = stale
        if note:
            entry["note"] = note
        self.entries.append(entry)

    def to_json(self) -> str:
        return json.dumps({"created_at": self.created_at, "vintages": self.entries}, indent=2)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Cache:
    """Vintage-keyed store of raw agency files."""

    def __init__(self, root: Path | str = DEFAULT_RAW_DIR) -> None:
        self.root = Path(root)

    def _dir(self, source: str, report_date: object) -> Path:
        if not source or "/" in source or "\\" in source or source.startswith("."):
            raise ValueError(f"invalid source name {source!r}")
        return self.root / source / parse_report_date(report_date).strftime("%Y-%m-%d")

    def vintages(self, source: str, report_date: object) -> list[Vintage]:
        """Every cached vintage, oldest first."""
        base = self._dir(source, report_date)
        if not base.is_dir():
            return []
        out = []
        for meta in sorted(base.glob(f"*/{_META}")):
            data = json.loads(meta.read_text(encoding="utf-8"))
            out.append(Vintage(**data))
        return sorted(out, key=lambda v: v.retrieved_at)

    def latest(self, source: str, report_date: object) -> Vintage | None:
        found = self.vintages(source, report_date)
        return found[-1] if found else None

    def store(
        self,
        source: str,
        report_date: object,
        result: FetchResult,
        *,
        retrieved_at: datetime | None = None,
    ) -> Vintage:
        """Write ``result`` as a new vintage; existing vintages are never overwritten."""
        when = (retrieved_at or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
        name = Path(result.filename).name
        if not name or name in (".", "..", _META):
            raise ValueError(f"invalid filename {result.filename!r}")
        target = self._dir(source, report_date) / when.strftime(_STAMP)
        if target.exists():
            raise FileExistsError(f"vintage {target} already exists")
        target.mkdir(parents=True)
        path = target / name
        path.write_bytes(result.content)
        vintage = Vintage(
            source=source,
            report_date=parse_report_date(report_date).strftime("%Y-%m-%d"),
            retrieved_at=when.isoformat(),
            origin=result.origin,
            filename=name,
            sha256=_sha256(result.content),
            size=len(result.content),
            path=str(path.resolve()),
        )
        (target / _META).write_text(json.dumps(asdict(vintage), indent=2), encoding="utf-8")
        return vintage

    def import_manual(
        self,
        source: str,
        report_date: object,
        file: Path | str,
        *,
        retrieved_at: datetime,
        origin: str,
    ) -> Vintage:
        """Cache a file a person downloaded (e.g. from NIC, which refuses scripted
        clients). ``retrieved_at`` is when it was downloaded; it is required, not guessed."""
        file = Path(file)
        return self.store(
            source,
            report_date,
            FetchResult(file.read_bytes(), file.name, f"manual:{origin}"),
            retrieved_at=retrieved_at,
        )

    def get(
        self,
        source: str,
        report_date: object,
        fetcher: Fetcher | None,
        policy: RefreshPolicy,
        manifest: RunManifest | None = None,
        *,
        now: datetime | None = None,
    ) -> Vintage:
        """The vintage to use for (source, report date) under ``policy``.

        Fresh cached vintage: used. Missing or stale: fetched if the policy allows the
        network and a fetcher is given. Otherwise a stale vintage raises
        StaleVintageError (or is used and flagged, with ``accept_stale``), and a missing
        one raises CacheMissError.
        """
        now = now or datetime.now(UTC)
        current = self.latest(source, report_date)
        if current is not None and not current.is_stale(policy, now):
            if manifest is not None:
                manifest.record(current, stale=False)
            return current
        if policy.allow_network and fetcher is not None:
            fresh = self.store(source, report_date, fetcher(), retrieved_at=now)
            if manifest is not None:
                manifest.record(fresh, stale=False)
            return fresh
        if current is None:
            raise CacheMissError(
                f"no cached {source} for {parse_report_date(report_date).date()} and the policy "
                "does not allow fetching one"
            )
        age = current.age(now)
        if not policy.accept_stale:
            raise StaleVintageError(
                f"{source} {current.report_date} vintage retrieved {current.retrieved_at} is "
                f"{age.days} days old (max {policy.max_age.days}); re-fetch it, or pass "
                "accept_stale=True to use it knowingly"
            )
        if manifest is not None:
            manifest.record(current, stale=True, note=f"used stale: {age.days} days old")
        return current

    def export(self, vintage: Vintage, destination: Path | str) -> Path:
        """Copy a cached file elsewhere (e.g. for inspection); the cache stays unchanged."""
        dest = Path(destination)
        shutil.copy2(vintage.path, dest)
        return dest
