"""蔵書検索の3条件を、新規セッションで比較する。"""
import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Literal

import jsonschema
from google.adk import Agent
from google.adk.models.lite_llm import LiteLlm, _to_litellm_response_format
from google.adk.runners import InMemoryRunner
from google.genai import types
from pydantic import BaseModel

MODEL = "openai/gemma-4-e4b"
QUERY = """蔵書データ:
- 『こころ』夏目漱石、1914年、貸出可
- 『坊っちゃん』夏目漱石、1906年、貸出中
- 『三四郎』夏目漱石、1908年、予約あり

質問: 夏目漱石の本で、今借りられるものはありますか？"""


class Book(BaseModel):
    title: str
    author: str
    year: int
    availability: Literal["available", "checked_out", "reserved"]


class S3(BaseModel):
    query_type: str
    items: list[Book]
    total_count: int
    summary: str


class S1(S3):
    note: str | None = None


def strict_schema(schema):
    # 検証環境の ADK が OpenAI 互換 API 向けに変換するスキーマを使う。
    return _to_litellm_response_format(schema, MODEL)["json_schema"]["schema"]


def add_schema_instruction(callback_context, llm_request):
    schema = strict_schema(llm_request.config.response_schema)
    assert schema == strict_schema(S1)
    llm_request.append_instructions([
        "Respond with a single JSON object that conforms to this JSON Schema. "
        'Output every property in the order listed under "properties", and nothing else:\n'
        + json.dumps(schema, ensure_ascii=False)
    ])


async def trial(condition, index, output):
    schema = S3 if condition == "C" else S1
    agent = Agent(
        name="library_agent",
        model=LiteLlm(model=MODEL, api_base="http://127.0.0.1:18297/v1", api_key="local"),
        instruction="あなたは図書館の蔵書検索アシスタントです。蔵書データをもとに、利用者の質問に答えてください。",
        output_schema=schema,
        before_model_callback=add_schema_instruction if condition == "B" else None,
    )
    runner = InMemoryRunner(agent=agent, app_name="library")
    session = await runner.session_service.create_session(app_name="library", user_id="reader")
    start = time.monotonic()
    event = None
    async for current in runner.run_async(
        user_id="reader", session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part(text=QUERY)]),
    ):
        if current.finish_reason:
            event = current
    elapsed = round(time.monotonic() - start, 2)
    await runner.close()
    if event is None:
        raise RuntimeError("終了理由がありません")
    text = "".join(p.text or "" for p in event.content.parts)
    parsed = valid = False
    try:
        obj = json.loads(text)
        parsed = True
        jsonschema.validate(obj, strict_schema(schema))
        valid = True
    except (ValueError, jsonschema.ValidationError):
        pass
    rec = dict(condition=condition, trial=index, finish=event.finish_reason.value,
               tokens=event.usage_metadata.candidates_token_count, elapsed=elapsed,
               parsed=parsed, valid=valid, trailing=len(text)-len(text.rstrip()), text=text)
    print(json.dumps(rec, ensure_ascii=False), file=output, flush=True)
    print(index, condition, rec["finish"], rec["tokens"], valid, rec["trailing"], elapsed, flush=True)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--rounds", type=int, default=20)
    args = parser.parse_args()
    if args.output.exists() and args.output.stat().st_size:
        raise FileExistsError(args.output)
    with args.output.open("a", encoding="utf-8") as output:
        for i in range(args.rounds):
            order = ("ABC", "BCA", "CAB")[i % 3]
            for condition in order:
                await trial(condition, i + 1, output)


if __name__ == "__main__":
    asyncio.run(main())
