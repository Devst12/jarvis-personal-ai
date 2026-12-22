from pathlib import Path

from app.config import Settings


def test_settings_load_environment_and_create_data_directories(
    monkeypatch, tmp_path: Path
) -> None:
    data_dir = tmp_path / "jarvis-data"
    monkeypatch.setenv("API_TOKEN", "test-token")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("TIMEZONE", "Asia/Kathmandu")
    monkeypatch.setenv("IDLE_SUMMARIES", "false")
    monkeypatch.setenv("IDLE_SUMMARIES_MIN_FREE_RAM_MB", "1536")

    settings = Settings(_env_file=None)

    assert settings.api_token == "test-token"
    assert settings.app_env == "test"
    assert settings.timezone == "Asia/Kathmandu"
    assert settings.idle_summaries is False
    assert settings.idle_summaries_min_free_ram_mb == 1536
    assert settings.db_path == data_dir / "jarvis.db"
    assert (data_dir / "logs").is_dir()
    assert (data_dir / "reports").is_dir()
    assert (data_dir / "backups").is_dir()
