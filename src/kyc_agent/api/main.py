import logging

from kyc_agent.api.app import create_app
from kyc_agent.guardrails import install_log_masking

logging.basicConfig(level=logging.INFO)  # gives the root logger a handler
install_log_masking()                    # PII-shaped text is redacted from every log line

app = create_app()  # run with: uv run uvicorn kyc_agent.api.main:app --reload
