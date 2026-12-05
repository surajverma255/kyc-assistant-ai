from langchain_groq import ChatGroq
from kyc_agent.config import settings

def get_llm():
    return ChatGroq(
        model=settings.llm_model,
        temperature=settings.llm_temperature,
        api_key=settings.groq_api_key,
        max_retries=3,
    )