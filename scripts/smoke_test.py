from pydantic import BaseModel, Field
from kyc_agent.llm import get_llm

llm = get_llm()

# Test 1: plain call
print(llm.invoke("Reply with the single word: ready").content)

# Test 2: structured output (preview of the next step)
class IdentityInfo(BaseModel):
    full_name: str = Field(description="Name as printed on the ID")
    date_of_birth: str = Field(description="ISO format YYYY-MM-DD")
    id_number: str

extractor = llm.with_structured_output(IdentityInfo)
text = "PASSPORT. Surname: SHARMA. Given names: ANITA. DOB 14 MAR 1991. No: Z1234567"
print(extractor.invoke(f"Extract identity fields:\n{text}"))