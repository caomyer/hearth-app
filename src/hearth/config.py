"""Where hearth keeps its state, and the secrets it needs to run."""

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

DATA_DIR_VARIABLE = "HEARTH_DATA_DIR"
LEDGER_VARIABLE = "HEARTH_LEDGER"
DATABASE_FILE = "hearth.sqlite3"
FEED_FILE = "feed.sqlite3"
"""The app database, whose presence in a data directory is what makes it a household's."""
_SIGNING_KEY_FILE = "signing.key"


@dataclass(frozen=True, slots=True)
class Settings:
    data_dir: Path
    signing_key: bytes
    # Set when served over HTTPS, so the session cookie is never sent in clear.
    secure_cookies: bool = False
    # A beancount ledger of the household's own, for hearth to inherit: optional, read and
    # never written. Without one, hearth keeps the books itself (``hearth.ownbooks``), over
    # the ledger it imported if there is one (`ledger_base`), which this may not be set beside.
    ledger: Path | None = None

    @property
    def database(self) -> Path:
        return self.data_dir / DATABASE_FILE

    @property
    def books_file(self) -> Path:
        """The books as hearth keeps them, written on every recompute and never read back:
        an output, unlike `ledger_base`."""
        return self.data_dir / "books.beancount"

    @property
    def ledger_base(self) -> Path:
        """Where the household's imported ledger is kept, frozen (``hearth.base``): an input,
        written once at its import and read on every recompute, unlike `books_file`."""
        return self.data_dir / "ledger-base"

    @property
    def feed_database(self) -> Path:
        """What Plaid sent, kept apart from the app database, which holds none of the bank's
        money (``hearth.plaid.feed``)."""
        return self.data_dir / FEED_FILE

    @classmethod
    def in_directory(
        cls, data_dir: Path, *, secure_cookies: bool = False, ledger: Path | None = None
    ) -> Settings:
        data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        return cls(data_dir, _signing_key(data_dir), secure_cookies, ledger)

    @classmethod
    def from_environment(cls) -> Settings:
        ledger = os.environ.get(LEDGER_VARIABLE)
        return cls.in_directory(
            data_dir_from_environment(),
            secure_cookies=os.environ.get("HEARTH_HTTPS") == "1",
            ledger=Path(ledger).expanduser() if ledger else None,
        )


def data_dir_from_environment() -> Path:
    """Where the environment says hearth keeps its state, whether or not anything is there."""
    default = Path.home() / ".local" / "share" / "hearth"
    return Path(os.environ.get(DATA_DIR_VARIABLE, default)).expanduser()


def _signing_key(data_dir: Path) -> bytes:
    """The key that signs session cookies, created on first run and readable only by its owner.

    Written whole beside its place and linked into it, so a process stopped part way leaves no
    key at all, never a short one, and of two first runs at once the second reads the first's."""
    path = data_dir / _SIGNING_KEY_FILE
    if path.exists():
        return path.read_bytes()
    return _write_signing_key(data_dir, replacing=False)


def new_signing_key(data_dir: Path) -> None:
    """Give a household just founded a signing key of its own, in place of any key there:
    nobody who could write in its folder before it was founded may know the key its session
    cookies are signed with. Written whole beside its place and moved into it, as any is."""
    _write_signing_key(data_dir, replacing=True)


def _write_signing_key(data_dir: Path, *, replacing: bool) -> bytes:
    path = data_dir / _SIGNING_KEY_FILE
    staged = data_dir / f".{_SIGNING_KEY_FILE}.{secrets.token_hex(8)}"
    descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as file:
            key = secrets.token_bytes(32)
            file.write(key)
            file.flush()
            os.fsync(file.fileno())
        if replacing:
            staged.replace(path)
            return key
        try:
            os.link(staged, path)
        except FileExistsError:
            return path.read_bytes()
    finally:
        staged.unlink(missing_ok=True)
    return key
