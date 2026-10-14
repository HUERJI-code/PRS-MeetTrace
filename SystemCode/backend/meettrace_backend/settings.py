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
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None):
        values = os.environ if environ is None else environ
        path = values.get("MEETTRACE_CONFIG_PATH")
        try:
            if path is not None and not path.strip():
                raise ValueError("blank configuration path")
            return cls(config_path=Path(path) if path is not None else DEFAULT_CONFIG,
                       log_level=values.get("MEETTRACE_LOG_LEVEL", "INFO"))
        except (ValueError, TypeError):
            raise StartupConfigurationError("Invalid runtime settings; check MEETTRACE_CONFIG_PATH and MEETTRACE_LOG_LEVEL.") from None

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
