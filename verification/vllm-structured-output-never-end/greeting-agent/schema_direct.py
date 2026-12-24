import json

from google.adk import Agent
from google.adk.models.lite_llm import LiteLlm
from pydantic import BaseModel


class Greeting(BaseModel):
    message: str
    note: str | None


model = LiteLlm(
    model="openai/gemma-4-e4b",
    api_base="http://127.0.0.1:18297/v1",
    api_key="local",
)

root_agent = Agent(
    name="greeting_agent",
    model=model,
    instruction=(
        "message に挨拶を書いてください。補足がなければ note は null にしてください。\n\n"
        "次の JSON Schema に従い、properties の順にすべての項目を含む "
        "JSON オブジェクトを 1 つだけ返してください。\n"
        + json.dumps(Greeting.model_json_schema(), ensure_ascii=False)
    ),
    output_schema=Greeting,
)
