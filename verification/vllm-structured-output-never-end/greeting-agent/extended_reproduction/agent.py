from google.adk import Agent
from google.adk.models.lite_llm import LiteLlm
from pydantic import BaseModel


class Greeting(BaseModel):
    message: str
    note: str | None = None
    language: str
    tone: str
    intent: str
    follow_up: str


root_agent = Agent(
    name="greeting_agent",
    model=LiteLlm(
        model="openai/gemma-4-e4b",
        api_base="http://127.0.0.1:18297/v1",
        api_key="local-probe",
    ),
    instruction="Greet the user warmly in the message field.",
    output_schema=Greeting,
)
