from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ApiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    jwt_secret: str = Field(min_length=32)  # fail fast on a weak or missing secret
    app_db_path: str = "kyc_app.db"
    checkpoint_db_path: str = "checkpoints.db"

    # Public-demo switches. OFF by default: a real deployment must never expose them.
    demo_mode: bool = False
    demo_cases_per_hour_per_ip: int = 10
    demo_cases_per_day_total: int = 150  # protects the free LLM quota from a viral link

    # Customer assistant
    customer_max_cases: int = 3                     # submissions per customer (loop/abuse guard)
    demo_chat_messages_per_hour_per_ip: int = 40
    demo_chat_messages_per_day_total: int = 600     # protects the free LLM quota
