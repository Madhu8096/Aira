import tempfile
from pathlib import Path
import pytest
from pydantic import Field, ValidationError

from backend.app.core.config import Settings, get_settings


def test_default_settings(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("AIRA_DATA_DIR", raising=False)
    settings = Settings(_env_file=None)

    assert settings.APP_NAME == "Aira AI"
    assert settings.APP_VERSION == "0.1.0"
    assert settings.ENVIRONMENT == "development"
    assert settings.DEBUG is False
    assert settings.HOST == "127.0.0.1"
    assert settings.PORT == 8000
    assert settings.DATABASE_NAME == "aira.db"
    assert settings.DATABASE_URL is None
    assert settings.MAX_BACKUPS_RETAINED == 5
    assert settings.MAX_PRE_RESTORE_BACKUPS == 3
    assert settings.BACKUP_DIR == settings.DATA_DIR / "backups"


def test_custom_settings_from_env(monkeypatch):
    monkeypatch.setenv("APP_NAME", "Custom Aira")
    monkeypatch.setenv("APP_VERSION", "1.2.3")
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("DEBUG", "true")
    monkeypatch.setenv("HOST", "127.0.0.1")
    monkeypatch.setenv("PORT", "9000")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./custom.db")

    settings = Settings()

    assert settings.APP_NAME == "Custom Aira"
    assert settings.APP_VERSION == "1.2.3"
    assert settings.ENVIRONMENT == "staging"
    assert settings.DEBUG is True
    assert settings.HOST == "127.0.0.1"
    assert settings.PORT == 9000
    assert settings.DATABASE_URL == "sqlite:///./custom.db"


def test_port_validation():
    # Valid boundary ports
    assert Settings(PORT=1).PORT == 1
    assert Settings(PORT=65535).PORT == 65535

    # Invalid ports
    with pytest.raises(ValidationError):
        Settings(PORT=0)

    with pytest.raises(ValidationError):
        Settings(PORT=65536)

    with pytest.raises(ValidationError):
        Settings(PORT=-1)


def test_host_validation():
    # Valid host
    assert Settings(HOST="127.0.0.1").HOST == "127.0.0.1"
    assert Settings(HOST="localhost").HOST == "localhost"

    # Empty host rejected
    with pytest.raises(ValidationError):
        Settings(HOST="")

    with pytest.raises(ValidationError):
        Settings(HOST="   ")


def test_environment_normalization():
    settings = Settings(ENVIRONMENT="  DEVELOPMENT  ")
    assert settings.ENVIRONMENT == "development"


def test_invalid_environment_rejected():
    with pytest.raises(ValidationError):
        Settings(ENVIRONMENT="invalid_env_name")


def test_production_debug_combination_forbidden():
    # Production with debug=True must raise ValidationError
    with pytest.raises(ValidationError, match="DEBUG mode must not be enabled in production"):
        Settings(ENVIRONMENT="production", DEBUG=True)

    # Production with debug=False is allowed
    prod_settings = Settings(ENVIRONMENT="production", DEBUG=False)
    assert prod_settings.ENVIRONMENT == "production"
    assert prod_settings.DEBUG is False


def test_production_host_0000_forbidden():
    # Production with host=0.0.0.0 must raise ValidationError
    with pytest.raises(ValidationError, match="HOST must not bind to 0.0.0.0 in production"):
        Settings(ENVIRONMENT="production", HOST="0.0.0.0", DEBUG=False)


def test_secrets_redacted_in_repr_and_str():
    class TestSettingsWithSecret(Settings):
        API_KEY: str = "super_secret_token_12345"
        DB_PASSWORD: str = "my_hidden_password"

    test_settings = TestSettingsWithSecret()
    repr_str = repr(test_settings)
    str_str = str(test_settings)
    safe_dict = test_settings.to_safe_dict()

    assert "super_secret_token_12345" not in repr_str
    assert "my_hidden_password" not in repr_str
    assert "******" in repr_str

    assert "super_secret_token_12345" not in str_str
    assert "******" in str_str

    assert safe_dict["API_KEY"] == "******"
    assert safe_dict["DB_PASSWORD"] == "******"
    assert safe_dict["DATA_DIR"] == "<APP_DATA_DIR>"


def test_hide_input_in_errors():
    class TestSettingsWithSensitiveType(Settings):
        SECRET_PORT: int = Field(default=8000)

    # When an invalid value is supplied, error message must not leak input_value
    with pytest.raises(ValidationError) as exc_info:
        TestSettingsWithSensitiveType(SECRET_PORT="unparseable_secret_val")

    assert "unparseable_secret_val" not in str(exc_info.value)


def test_database_url_resolution_and_masking(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings_default = Settings(ENVIRONMENT="development", _env_file=None)
    assert "aira.db" in settings_default.resolved_database_url
    assert settings_default.safe_database_url == "sqlite:///<APP_DATA_DIR>/aira.db"

    settings_test = Settings(ENVIRONMENT="test", _env_file=None)
    assert settings_test.resolved_database_url == "sqlite:///:memory:"
    assert settings_test.safe_database_url == "sqlite:///:memory:"

    settings_custom = Settings(DATABASE_URL="sqlite:///C:/Users/SecretUser/data.db", _env_file=None)
    assert settings_custom.resolved_database_url == "sqlite:///C:/Users/SecretUser/data.db"
    assert settings_custom.safe_database_url == "sqlite:///<APP_DATA_DIR>/aira.db"


def test_database_url_validation():
    # Valid SQLite URL formats
    assert Settings(DATABASE_URL="sqlite:///C:/test.db").DATABASE_URL == "sqlite:///C:/test.db"
    assert Settings(DATABASE_URL="sqlite:///:memory:").DATABASE_URL == "sqlite:///:memory:"
    assert Settings(DATABASE_URL="sqlite://").DATABASE_URL == "sqlite://"
    assert Settings(DATABASE_URL="sqlite+pysqlite:///test.db").DATABASE_URL == "sqlite+pysqlite:///test.db"
    assert Settings(DATABASE_URL=None).DATABASE_URL is None
    assert Settings(DATABASE_URL="   ").DATABASE_URL is None

    # Invalid non-SQLite URL schemes must be rejected
    with pytest.raises(ValidationError, match="Unsupported database scheme in DATABASE_URL"):
        Settings(DATABASE_URL="postgresql://user:pass@localhost:5432/mydb")

    with pytest.raises(ValidationError, match="Unsupported database scheme in DATABASE_URL"):
        Settings(DATABASE_URL="mysql://user:pass@localhost:3306/mydb")

    with pytest.raises(ValidationError, match="Unsupported database scheme in DATABASE_URL"):
        Settings(DATABASE_URL="mongodb://localhost:27017")

    with pytest.raises(ValidationError, match="Unsupported database scheme in DATABASE_URL"):
        Settings(DATABASE_URL="http://localhost:8000/db")


def test_env_file_loading_and_precedence(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("APP_NAME=FromDotEnv\nPORT=9100\n", encoding="utf-8")

    class CustomEnvSettings(Settings):
        model_config = Settings(model_config={"env_file": str(env_file)}).model_config

    # Loads from env file
    settings = CustomEnvSettings(_env_file=str(env_file))
    assert settings.APP_NAME == "FromDotEnv"
    assert settings.PORT == 9100

    # System environment variable overrides .env file
    monkeypatch.setenv("APP_NAME", "FromSystemEnv")
    settings_override = CustomEnvSettings(_env_file=str(env_file))
    assert settings_override.APP_NAME == "FromSystemEnv"
    assert settings_override.PORT == 9100


def test_get_settings_cache():
    get_settings.cache_clear()
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2
    get_settings.cache_clear()


def test_max_backups_retained_validation():
    # Valid values >= 1
    assert Settings(MAX_BACKUPS_RETAINED=1).MAX_BACKUPS_RETAINED == 1
    assert Settings(MAX_BACKUPS_RETAINED=10).MAX_BACKUPS_RETAINED == 10

    # Invalid values < 1 rejected
    with pytest.raises(ValidationError, match="MAX_BACKUPS_RETAINED must be a positive integer"):
        Settings(MAX_BACKUPS_RETAINED=0)

    with pytest.raises(ValidationError, match="MAX_BACKUPS_RETAINED must be a positive integer"):
        Settings(MAX_BACKUPS_RETAINED=-5)


def test_max_pre_restore_backups_validation():
    # Valid values >= 1
    assert Settings(MAX_PRE_RESTORE_BACKUPS=1).MAX_PRE_RESTORE_BACKUPS == 1
    assert Settings(MAX_PRE_RESTORE_BACKUPS=5).MAX_PRE_RESTORE_BACKUPS == 5

    # Invalid values < 1 rejected
    with pytest.raises(ValidationError, match="MAX_PRE_RESTORE_BACKUPS must be a positive integer"):
        Settings(MAX_PRE_RESTORE_BACKUPS=0)

    with pytest.raises(ValidationError, match="MAX_PRE_RESTORE_BACKUPS must be a positive integer"):
        Settings(MAX_PRE_RESTORE_BACKUPS=-2)


def test_backup_dir_resolution_and_masking(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings = Settings(_env_file=None)
    assert settings.BACKUP_DIR == settings.DATA_DIR / "backups"

    safe_dict = settings.to_safe_dict()
    assert safe_dict["DATA_DIR"] == "<APP_DATA_DIR>"
    assert safe_dict["BACKUP_DIR"] == "<APP_DATA_DIR>/backups"

