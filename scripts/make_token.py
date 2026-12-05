"""Dev-only: mint a login token.   uv run python scripts/make_token.py alice analyst"""
import sys

from kyc_agent.api.auth import issue_token
from kyc_agent.api.settings import ApiSettings

if len(sys.argv) != 3:
    sys.exit("usage: make_token.py <user_id> <submitter|analyst|senior_analyst|auditor>")

print(issue_token(sys.argv[1], sys.argv[2], ApiSettings().jwt_secret, minutes=120))
