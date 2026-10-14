"""Runtime settings; paths are anchored to the repository, never caller cwd."""
import os
from pathlib import Path
from typing import Literal, Mapping
from pydantic import Field, ValidationError
from meettrace_contracts import Contract
from meettrace_contracts.config import PublicConfig, load_config

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = REPOSITORY_ROOT / "SystemCode" / "config" / "project.example.json"

class StartupConfigurationError(RuntimeError):
    """Safe startup diagnostic: no input values, file paths or exception details."""

class RuntimeSettings(Contract):
    config_path: Path = Field(default=DEFAULT_CONFIG)
    database_path: Path = Field(default=REPOSITORY_ROOT / "Dataset/runtime/meettrace.sqlite3")
    storage_path: Path = Field(default=REPOSITORY_ROOT / "Dataset/runtime/meetings")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None):
        values = os.environ if environ is None else environ
        path = values.get("MEETTRACE_CONFIG_PATH")
        try:
            if path is not None and not path.strip():
                raise ValueError("blank configuration path")
            for name in ("MEETTRACE_DATABASE_PATH", "MEETTRACE_STORAGE_PATH"):
                if name in values and not values[name].strip():
                    raise ValueError("blank persistence path")
            return cls(database_path=Path(values.get("MEETTRACE_DATABASE_PATH", "Dataset/runtime/meettrace.sqlite3")),
                       storage_path=Path(values.get("MEETTRACE_STORAGE_PATH", "Dataset/runtime/meetings")), config_path=Path(path) if path is not None else DEFAULT_CONFIG,
                       log_level=values.get("MEETTRACE_LOG_LEVEL", "INFO"))
        except (ValueError, TypeError):
            raise StartupConfigurationError("Invalid runtime settings; check MEETTRACE runtime path and log level variables.") from None

    def resolved_config_path(self):
        path = self.config_path
        return (path if path.is_absolute() else REPOSITORY_ROOT / path).resolve()

    def public_config(self) -> PublicConfig:
        try:
            return load_config(self.resolved_config_path())
        except FileNotFoundError:
            raise StartupConfigurationError("Public configuration file is missing.") from None
        except (OSError, UnicodeError):
            raise StartupConfigurationError("Public configuration file cannot be read.") from None
        except (ValidationError, ValueError):
            raise StartupConfigurationError("Public configuration is invalid; validate its contract fields.") from None

    def persistence_paths(self):
        from .persistence.database import secure_path
        try:
            paths = [secure_path(p if p.is_absolute() else REPOSITORY_ROOT / p) for p in (self.database_path,self.storage_path)]
            if paths[0] == paths[1] or paths[0].is_relative_to(paths[1]):
                raise ValueError("database cannot be inside meetings storage")
            return tuple(paths)
        except (ValueError, OSError, RuntimeError):
            raise StartupConfigurationError("Persistence paths are invalid or unsafe.") from None
