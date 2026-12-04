"""Centralized configuration module for Aira AI backend."""

from functools import lru_cache
import os
from pathlib import Path
from typing import Any, Literal, Self
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Base directory paths for locating configuration files
APP_DIR = Path(__file__).resolve().parent.parent  # backend/app
BACKEND_DIR = APP_DIR.parent                     # backend
ROOT_DIR = BACKEND_DIR.parent                    # AiraAI workspace root


def get_default_data_dir(environment: str = "development") -> Path:
    """Return application data directory according to the environment.

    - Production uses %LOCALAPPDATA%/AiraAI on Windows (or ~/.aira fallback).
    - Development uses the workspace ./data directory.
    - Can be explicitly overridden via AIRA_DATA_DIR environment variable.
    """
    custom_dir = os.environ.get("AIRA_DATA_DIR")
    if custom_dir:
        return Path(custom_dir)

    if environment == "production":
        for env_var in ("LOCALAPPDATA", "APPDATA"):
            app_data = os.environ.get(env_var)
            if app_data:
                return Path(app_data) / "AiraAI"
        return Path.home() / ".aira"

    return ROOT_DIR / "data"


class Settings(BaseSettings):
    """Application settings with environment variable and .env file loading."""

    APP_NAME: str = Field(default="Aira AI", description="Application name")
    APP_VERSION: str = Field(default="0.1.0", description="Application version")
    ENVIRONMENT: Literal["development", "staging", "production", "test"] = Field(
        default="development",
        description="Application deployment environment",
    )
    DEBUG: bool = Field(
        default=False,
        description="Debug mode (must default to False for security)",
    )
    HOST: str = Field(
        default="127.0.0.1",
        description="Host interface to bind (defaults to loopback for local security)",
    )
    PORT: int = Field(
        default=8000,
        description="Port for HTTP sidecar server",
    )

    # Database configuration
    DATA_DIR: Path = Field(
        default_factory=get_default_data_dir,
        description="Application data directory for storage and database",
    )
    DATABASE_NAME: str = Field(
        default="aira.db",
        description="SQLite database file name",
    )
    DATABASE_URL: str | None = Field(
        default=None,
        description="Custom SQLite database connection URL",
    )
    BACKUP_DIR: Path | None = Field(
        default=None,
        description="Directory for SQLite database backups (defaults to DATA_DIR / 'backups')",
    )
    MAX_BACKUPS_RETAINED: int = Field(
        default=5,
        description="Maximum number of backup files to retain",
    )
    MAX_PRE_RESTORE_BACKUPS: int = Field(
        default=3,
        description="Maximum number of pre-restore safety backups to retain",
    )

    # Local LLM Provider configuration
    LLM_PROVIDER: Literal["mock", "ollama"] = Field(
        default="mock",
        description="Active LLM provider (mock or ollama)",
    )
    OLLAMA_BASE_URL: str = Field(
        default="http://127.0.0.1:11434",
        description="Local Ollama service HTTP endpoint",
    )
    OLLAMA_MODEL: str = Field(
        default="qwen2.5:3b",
        description="Default local model name to run via Ollama",
    )
    OLLAMA_TIMEOUT_SECONDS: float = Field(
        default=120.0,
        description="Maximum seconds to wait for Ollama response chunks",
    )
    OLLAMA_TEMPERATURE: float = Field(
        default=0.7,
        description="Default generation temperature for local model",
    )

    # Speech-to-Text (STT) Provider configuration
    STT_PROVIDER: Literal["mock", "faster-whisper"] = Field(
        default="faster-whisper",
        description="Active STT provider (mock or faster-whisper)",
    )
    STT_MODEL_SIZE: str = Field(
        default="base",
        description="Model size or tag for local Faster-Whisper",
    )
    STT_MODEL_PATH: str | None = Field(
        default=None,
        description="Explicit directory path to converted Faster-Whisper model",
    )
    STT_DEVICE: str = Field(
        default="cpu",
        description="Inference device for STT computation (strictly cpu for 15W TDP)",
    )
    STT_COMPUTE_TYPE: str = Field(
        default="int8",
        description="Quantized compute type for CTranslate2 (int8 recommended for CPU)",
    )
    STT_CPU_THREADS: int = Field(
        default=4,
        description="Maximum CPU threads allocated to CTranslate2 (max 4 to protect 15W TDP)",
    )
    STT_NUM_WORKERS: int = Field(
        default=1,
        description="Number of parallel workers for Faster-Whisper transcription",
    )

    # Text-to-Speech (TTS) Provider configuration
    TTS_ENABLED: bool = Field(
        default=True,
        description="Master switch enabling or disabling Text-to-Speech service",
    )
    TTS_PROVIDER: Literal["mock", "hybrid", "piper", "espeak"] = Field(
        default="hybrid",
        description="Active TTS provider (mock, hybrid, piper, or espeak)",
    )
    TTS_DEFAULT_LANGUAGE: str = Field(
        default="en",
        description="Default spoken language code for speech synthesis (en, hi, te)",
    )
    TTS_PIPER_EXECUTABLE: str = Field(
        default=r"C:\Users\Dell\AppData\Local\AiraAI\runtimes\piper\piper.exe",
        description="Path to Piper standalone executable",
    )
    TTS_ESPEAK_EXECUTABLE: str = Field(
        default=r"C:\Users\Dell\AppData\Local\AiraAI\runtimes\espeak-ng\eSpeak NG\espeak-ng.exe",
        description="Path to eSpeak NG standalone executable",
    )
    TTS_ESPEAK_PATH: str = Field(
        default=r"C:\Users\Dell\AppData\Local\AiraAI\runtimes\espeak-ng\eSpeak NG",
        description="Directory containing espeak-ng-data for --path option",
    )
    TTS_ENGLISH_MODEL_PATH: str = Field(
        default=r"C:\Users\Dell\AppData\Local\AiraAI\models\tts\en_US-libritts_r-medium.onnx",
        description="Path to English Piper ONNX voice checkpoint",
    )
    TTS_HINDI_MODEL_PATH: str = Field(
        default=r"C:\Users\Dell\AppData\Local\AiraAI\models\tts\hi_IN-rohan-medium.onnx",
        description="Path to Hindi Piper ONNX voice checkpoint",
    )
    TTS_TIMEOUT_SECONDS: float = Field(
        default=30.0,
        description="Maximum seconds permitted for audio synthesis before timeout",
    )
    TTS_MAX_TEXT_LENGTH: int = Field(
        default=2000,
        description="Maximum character length allowed per synthesis request",
    )
    TTS_MAX_AUDIO_BYTES: int = Field(
        default=10 * 1024 * 1024,
        description="Maximum generated audio size permitted in memory (10 MB default)",
    )

    model_config = SettingsConfigDict(
        env_file=(
            str(ROOT_DIR / ".env"),
            str(BACKEND_DIR / ".env"),
            ".env",
        ),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    @field_validator("PORT")
    @classmethod
    def validate_port(cls, v: int) -> int:
        if not (1 <= v <= 65535):
            raise ValueError(f"PORT must be between 1 and 65535, got {v}")
        return v

    @field_validator("HOST")
    @classmethod
    def validate_host(cls, v: str) -> str:
        v_clean = v.strip()
        if not v_clean:
            raise ValueError("HOST cannot be empty")
        return v_clean

    @field_validator("ENVIRONMENT", mode="before")
    @classmethod
    def normalize_environment(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("MAX_BACKUPS_RETAINED")
    @classmethod
    def validate_max_backups_retained(cls, v: int) -> int:
        if v < 1:
            raise ValueError(f"MAX_BACKUPS_RETAINED must be a positive integer (>= 1), got {v}")
        return v

    @field_validator("MAX_PRE_RESTORE_BACKUPS")
    @classmethod
    def validate_max_pre_restore_backups(cls, v: int) -> int:
        if v < 1:
            raise ValueError(f"MAX_PRE_RESTORE_BACKUPS must be a positive integer (>= 1), got {v}")
        return v

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, v: str | None) -> str | None:
        """Validate that custom DATABASE_URL strictly uses supported SQLite schemes."""
        if v is None:
            return None
        v_clean = v.strip()
        if not v_clean:
            return None

        lowered = v_clean.lower()
        if not (lowered.startswith("sqlite://") or lowered.startswith("sqlite+pysqlite://")):
            raise ValueError(
                f"Unsupported database scheme in DATABASE_URL: '{v_clean}'. "
                "Only SQLite URLs are permitted."
            )
        return v_clean

    @field_validator("OLLAMA_BASE_URL")
    @classmethod
    def validate_ollama_base_url(cls, v: str) -> str:
        """Enforce that Ollama endpoint strictly binds to local loopback addresses."""
        v_clean = v.strip().rstrip("/")
        lowered = v_clean.lower()
        if not (lowered.startswith("http://127.0.0.1") or lowered.startswith("http://localhost")):
            raise ValueError(
                f"OLLAMA_BASE_URL must strictly point to a local loopback interface (http://127.0.0.1 or http://localhost), got '{v_clean}'"
            )
        return v_clean

    @model_validator(mode="before")
    @classmethod
    def resolve_default_directories(cls, values: Any) -> Any:
        if isinstance(values, dict):
            env = values.get("ENVIRONMENT", "development")
            if isinstance(env, str):
                env = env.strip().lower()
            if "DATA_DIR" not in values:
                values["DATA_DIR"] = get_default_data_dir(env)
            if "BACKUP_DIR" not in values or values["BACKUP_DIR"] is None:
                data_dir = values.get("DATA_DIR")
                if isinstance(data_dir, (str, Path)):
                    values["BACKUP_DIR"] = Path(data_dir) / "backups"
                else:
                    values["BACKUP_DIR"] = get_default_data_dir(env) / "backups"
        return values

    @model_validator(mode="after")
    def validate_security_constraints(self) -> Self:
        """Enforce production security constraints for sidecar assistant."""
        if self.ENVIRONMENT == "production":
            if self.DEBUG:
                raise ValueError("DEBUG mode must not be enabled in production environment")
            if self.HOST == "0.0.0.0":
                raise ValueError(
                    "HOST must not bind to 0.0.0.0 in production; use loopback (127.0.0.1)"
                )
        return self

    @property
    def resolved_database_url(self) -> str:
        """Return the effective SQLite database connection URL."""
        if self.DATABASE_URL:
            return self.DATABASE_URL
        if self.ENVIRONMENT == "test":
            return "sqlite:///:memory:"
        db_file = self.DATA_DIR / self.DATABASE_NAME
        return f"sqlite:///{db_file.as_posix()}"

    @property
    def safe_database_url(self) -> str:
        """Return a sanitized database representation masking user filesystem paths."""
        if (self.DATABASE_URL and ":memory:" in self.DATABASE_URL) or self.ENVIRONMENT == "test":
            return "sqlite:///:memory:"
        return f"sqlite:///<APP_DATA_DIR>/{self.DATABASE_NAME}"

    def to_safe_dict(self) -> dict[str, Any]:
        """Return configuration as a dictionary, masking sensitive values and paths."""
        sensitive_keywords = {"secret", "token", "password", "key", "auth", "credential"}
        data = self.model_dump()
        for field_name, value in data.items():
            if any(keyword in field_name.lower() for keyword in sensitive_keywords):
                data[field_name] = "******"
        if "DATA_DIR" in data:
            data["DATA_DIR"] = "<APP_DATA_DIR>"
        if "BACKUP_DIR" in data:
            data["BACKUP_DIR"] = "<APP_DATA_DIR>/backups"
        if "DATABASE_URL" in data and data["DATABASE_URL"]:
            data["DATABASE_URL"] = self.safe_database_url
        return data

    def __repr__(self) -> str:
        """Safe string representation without exposing secrets."""
        return f"Settings({self.to_safe_dict()})"

    def __str__(self) -> str:
        """Safe string representation matching __repr__."""
        return self.__repr__()


@lru_cache()
def get_settings() -> Settings:
    """Return a cached instance of application settings."""
    return Settings()
