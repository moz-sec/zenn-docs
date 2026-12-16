# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models.lite_llm import LiteLlm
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
    instruction="message フィールドでユーザーに温かく挨拶してください。",
    output_schema=Greeting,
)

app = App(
    root_agent=root_agent,
    name="app",
)
