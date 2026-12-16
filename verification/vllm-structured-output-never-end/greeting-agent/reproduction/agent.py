from google.adk import Agent
from google.adk.models.lite_llm import LiteLlm
from google.genai import types
from pydantic import BaseModel


class Greeting(BaseModel):
    message: str
    note: str | None = None


root_agent = Agent(
    name="greeting_agent",
    model=LiteLlm(
        model="openai/gemma-4-e4b",
        api_base="http://127.0.0.1:18297/v1",
        api_key="local-probe",
    ),
    instruction="Greet the user warmly in the message field.",
    output_schema=Greeting,
    generate_content_config=types.GenerateContentConfig(
        temperature=1, seed=115, max_output_tokens=1024
    ),
)
