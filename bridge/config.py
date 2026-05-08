from pydantic import Field, field_validator
from pydantic_settings import BaseSettings


class BridgeConfig(BaseSettings):
    tmux_session: str = Field(default="opencode")
    opencode_cmd: str = Field(default="opencode")
    workdir: str | None = Field(default=None)
    hermes_cli_path: str = Field(default="~/.hermes/hermes-agent/hermes_cli/main.py")
    webhook_port: int = Field(default=8699)
    poll_interval: float = Field(default=2.0)
    message_timeout: int = Field(default=300)
    max_queue_size: int = Field(default=100)
    max_clarification_rounds: int = Field(default=5)
    session_timeout: int = Field(default=600)

    @field_validator("poll_interval")
    @classmethod
    def poll_interval_must_be_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("poll_interval must be > 0")
        return v

    @field_validator("message_timeout")
    @classmethod
    def message_timeout_must_be_positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("message_timeout must be > 0")
        return v

    @field_validator("max_queue_size")
    @classmethod
    def max_queue_size_must_be_positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("max_queue_size must be > 0")
        return v

    model_config = {"env_prefix": "BRIDGE_", "extra": "ignore"}


def config_from_env() -> BridgeConfig:
    return BridgeConfig()
