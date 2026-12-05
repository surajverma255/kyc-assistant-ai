import os

# Tests must NEVER reach the real LLM. Force a dummy key (not setdefault) so that
# a real key from the shell or .env can never leak into a test run: any test that
# accidentally calls the model then fails loudly instead of silently spending quota.
os.environ["GROQ_API_KEY"] = "test-key-not-used"

# Same rule for the API settings: tests must not depend on the developer's .env or shell.
# (A real .env with DEMO_MODE=true once made the "demo is off" tests run with demo ON.)
from kyc_agent.api.settings import ApiSettings  # noqa: E402

ApiSettings.model_config["env_file"] = None
for _name in ApiSettings.model_fields:
    os.environ.pop(_name.upper(), None)
