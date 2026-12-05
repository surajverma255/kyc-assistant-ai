from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    groq_api_key: str
    llm_model: str = "openai/gpt-oss-120b"
    llm_temperature: float = 0.0   # deterministic as possible for compliance

settings = Settings()