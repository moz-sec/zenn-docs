"""記事の 2 通りのエージェントで、実際に送る JSON と応答を検証する。"""
import asyncio
import json
from unittest.mock import patch

import httpx
import jsonschema
from google.adk.runners import InMemoryRunner
from google.genai import types

import schema_callback
import schema_direct


async def check(example):
    requests = []
    send = httpx.AsyncClient.send

    async def capture(client, request, **kwargs):
        if str(request.url) == "http://127.0.0.1:18297/v1/chat/completions":
            requests.append(json.loads(request.content))
        return await send(client, request, **kwargs)

    name = example.__name__
    runner = InMemoryRunner(agent=example.root_agent, app_name=name)
    session = await runner.session_service.create_session(app_name=name, user_id="reader")
    message = types.Content(role="user", parts=[types.Part(text="こんにちは！")])
    final = None
    try:
        with patch.object(httpx.AsyncClient, "send", capture):
            async for event in runner.run_async(
                user_id="reader", session_id=session.id, new_message=message
            ):
                if event.is_final_response():
                    final = event
    finally:
        await runner.close()

    assert requests, "vLLM へのリクエストを確認できませんでした"
    body = requests[-1]
    print(name, json.dumps(body, ensure_ascii=False))
    prompt = "\n".join(m["content"] for m in body["messages"] if m["role"] == "system")
    expected = example.Greeting.model_json_schema()
    assert json.dumps(expected, ensure_ascii=False) in prompt
    fmt = body["response_format"]
    assert fmt["type"] == "json_schema"
    schema = fmt["json_schema"]["schema"]
    assert fmt["json_schema"]["strict"] is True
    assert schema == {**expected, "additionalProperties": False}
    assert final and final.finish_reason == types.FinishReason.STOP, final
    text = "".join(part.text or "" for part in final.content.parts)
    print(name, final.finish_reason.value, text)
    result = json.loads(text)
    jsonschema.validate(result, schema)
    example.Greeting.model_validate(result)
    assert list(result) == ["message", "note"]


async def main():
    for example in (schema_direct, schema_callback):
        await check(example)


if __name__ == "__main__":
    asyncio.run(main())
