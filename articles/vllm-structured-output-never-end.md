---
title: "vLLMの構造化出力でレスポンスが返らない"
emoji: "🦅"
type: "tech" # tech: 技術記事 / idea: アイデア
topics: [vllm, jsonschema, llm, adk]
published: false
---

# ADK で `output_schema` を指定するとレスポンスが返らない

Google が公開している [Agent Development Kit（ADK）](https://adk.dev/) を利用すると、自分のエージェントを構築することができます。
AIエージェントに限らずなのですが、LLM には構造化出力（Structured Output）という機能があり、従来はプロンプトでフォーマットを指定して出力を LLM に委ねていたものを、先にデータ構造を定義してそれを強制することができます。
2024年8月に OpenAI が構造化出力をサポートしてから、他の LLM も対応したようです。
https://openai.com/ja-JP/index/introducing-structured-outputs-in-the-api/

ADK のサンプルコードを元に、構造化出力を指定したプログラムが以下になります。
Pythonだとクラスを作成してデータ型を定義し、Agent() の `output_schema` で指定することで、出力フォーマットを指定することができます。

```python
from google.adk import Agent
from pydantic import BaseModel

class Greeting(BaseModel):
    message: str
    note: str | None = None

root_agent = Agent(
    name="greeting_agent",
    model="gemini-3.5-flash",
    instruction="Greet the user warmly in the message field.",
    output_schema=Greeting,
)
```

このようなプログラムを書いたときに、`model` 引数で Gemini を指定した場合には問題なく動作するのですが、vLLM でホストしたモデルを使う場合にはレスポンスが返ってこないことがありました。

# vLLM でモデルを起動して、リクエストを送ってみる

まず、vLLM をでモデルを動かします。
Cloud Run で動かしたり、ローカルマシンが Linux であれば、[vLLM コンテナ](https://docs.vllm.ai/en/stable/deployment/docker/) を使うことができますが、今回は Mac で検証するため、[vLLM Metal](https://github.com/vllm-project/vllm-metal) を使用します。
モデルは Gemma 4 E4B を使用するため、[mlx-community/gemma-4-e4b-it-8bit](https://huggingface.co/mlx-community/gemma-4-e4b-it-8bit/tree/main) を事前にダウンロードしておきます。

```bash
VLLM_METAL_BACKEND=mlx vllm serve ~/gemma-4-e4b-it-8bit \
  --served-model-name gemma-4-e4b \
  --host 127.0.0.1 \
  --port 18297 \
  --language-model-only \
  --max-model-len 2048 \
  --max-num-seqs 4 \
  --max-num-batched-tokens 512
```

モデルが起動したら、リクエストを送り、レスポンスを確認します。

```bash
curl -fsS http://127.0.0.1:18297/v1/models
```

この起動例では、モデル一覧の `data[].id` に `gemma-4-e4b` が表示されます。その名前を `model` に指定し、まずは「こんにちは！」と送ってみます。

```bash
curl -fsS http://127.0.0.1:18297/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "gemma-4-e4b",
    "messages": [{"role": "user", "content": "こんにちは！"}],
    "max_tokens": 128
  }' | jq -r '.choices[0].message.content'
```

これで挨拶の本文を確認できます。別のサーバーが `gemma-4-34b` という名前でモデルを公開している場合は、URL をそのサーバーに合わせ、`model` にも一覧に表示された `gemma-4-34b` を指定します。

先ほどの ADK の例では `model` に Gemini を使っていましたが、vLLM でセルフホストする場合は、LiteLLM を使います。
OpenAI 互換 API に対応しているモデルであれば、`openai/` プレフィックスで書くことで URL が組み立てられます。
今回はローカルで認証なしのサーバーを起動したので、API キーにはダミー値を使っています。

```python
from google.adk import Agent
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
    instruction="Greet the user warmly in the message field.",
    output_schema=Greeting,
)
```

# JSON を閉じられないのに、なぜ空白は出せるのか

冒頭の挨拶の例で考えてみます。返したいのは挨拶文 `message` と補足 `note` の 2 項目です。ADK 2.9.2 から LiteLLM 経由で strict な JSON Schema を送ると、Python では省略できる `note: str | None = None` も必須キーになります。補足がないときの完成形はこうです。

```json
{ "message": "こんにちは！", "note": null }
```

利用者の入力を「こんにちは！」に固定し、ADK が vLLM に送る `messages` と `response_format` を記録しました。その内容を vLLM に直接送り、温度 1、seed 115 で得られた出力がこちらです。末尾の空白は省いています。

```text
{
"message": "こんにちは！私はgreeting_agentです。今日はどのようなご用件でしょうか？😊"
```

モデルは挨拶を 23 トークンで書き、`message` の閉じ引用符まで出力しました。そのあとに続いたのは、改行とスペース 2 個の繰り返しです。残りの **1,001 トークン（空白 1,501 文字）** を使い切り、`note` を書く前に `finish_reason: "length"` で終了しました。

この位置で `}` を出すと、必須の `note` が欠けます。実際の出力トークン ID を先頭から xgrammar 0.2.8 に再入力して、閉じ引用符の直後で次に選べるトークンを調べました。

| 次の候補           | xgrammar の判定 |
| ------------------ | --------------- |
| `}`、終了トークン  | 禁止            |
| `,`                | 許可            |
| 空白だけのトークン | 97 種を許可     |

カンマを選べば `note` に進めます。一方、JSON では値とカンマの間に空白を置けるので、改行を選んでも次の位置でまた改行を選べます。実際に続いた 1,001 トークンはすべて文法に沿っていました。同じ閉じ引用符の位置から制約を外して次の 1 トークンを greedy 生成しても、モデルが選んだのは改行でした。

## スキーマをプロンプトにも書くとどうなるか

今回使った vLLM 0.34.0 の汎用 Hugging Face レンダラーでは、API の `response_format` に渡したスキーマは xgrammar が参照しますが、モデルが読むプロンプトには自動で追加されません。vLLM の公式ドキュメントには、スキーマと各項目の埋め方をプロンプトにも示すと結果が改善することがある、という Tip があります。[レンダラーの実装](https://github.com/vllm-project/vllm/blob/v0.34.0/vllm/renderers/params.py#L149-L154)・[Structured Outputs のドキュメント](https://docs.vllm.ai/en/v0.34.0/features/structured_outputs/)

そこで API に渡すスキーマを一行の JSON にして system メッセージの末尾にも追加し、全項目をプロパティ順に返すよう指示しました。同じ「こんにちは！」と seed 115 で、今度は 30 トークンで `note` まで含む JSON が完成しました。ADK 経由でも同じシードで呼び出すと、指示の追記前は `MAX_TOKENS`、追記後は `STOP` がイベントに記録されました。

もう一つ、プロンプトを変えずに、xgrammar が許す空白をサーバー側で制限する方法も試しました。冒頭の起動コマンドの最後を次のように変更してサーバーを再起動します。

```bash
--structured-outputs-config '{"backend":"xgrammar","disable_any_whitespace":true}'
```

温度 1、同じ 20 シード（101〜120）での結果です。`stop` で終了し、かつ JSON がスキーマに適合した回数を数えました。

| 挨拶の指示文           | xgrammar の空白設定 | 完了数 |
| ---------------------- | ------------------- | -----: |
| 挨拶の指示だけ         | 既定                |  19/20 |
| スキーマと項目順を追記 | 既定                |  20/20 |
| 挨拶の指示だけ         | 空白を制限          |  18/20 |
| スキーマと項目順を追記 | 空白を制限          |  20/20 |

既定設定でも、温度 0・seed 101 では完了しました。スキーマを指示文に追記すると、空白が続いた seed 115 も完了しました。空白制限だけを有効にした条件では、seed 108 と 115 が別の位置で上限に達しました。この 2 件は `message` の文字列を閉じる前に絵文字を出し続けています。構文上の空白を制限しても、文字列の中に次の文字を足すことはできます。

:::details 挨拶の例を curl で再現する

冒頭のテキスト専用の起動コマンドを使いました。
以下を `request.json` に保存します
。system メッセージの後半は ADK 2.9.2 が加えたエージェント名です。`return_token_ids` は出力を xgrammar で再生するために指定しました。

```json
{
  "model": "gemma-4-e4b",
  "messages": [
    {
      "role": "system",
      "content": "Greet the user warmly in the message field.\n\nYou are an agent. Your internal name is \"greeting_agent\"."
    },
    {
      "role": "user",
      "content": "こんにちは！"
    }
  ],
  "response_format": {
    "type": "json_schema",
    "json_schema": {
      "name": "Greeting",
      "strict": true,
      "schema": {
        "properties": {
          "message": {
            "title": "Message",
            "type": "string"
          },
          "note": {
            "anyOf": [
              {
                "type": "string"
              },
              {
                "type": "null"
              }
            ],
            "default": null,
            "title": "Note"
          }
        },
        "required": ["message", "note"],
        "title": "Greeting",
        "type": "object",
        "additionalProperties": false
      }
    }
  },
  "temperature": 1,
  "seed": 115,
  "max_tokens": 1024,
  "return_token_ids": true
}
```

```bash
curl -fsS http://127.0.0.1:18297/v1/chat/completions \
  -H 'Content-Type: application/json' \
  --data-binary @request.json > response.json

jq '{finish_reason: .choices[0].finish_reason,
     completion_tokens: .usage.completion_tokens,
     tail: .choices[0].message.content[-60:]}' response.json
```

スキーマを指示文にも渡す条件では、次のコードでリクエストを作り、curl のファイル名を `@request-with-schema.json` に替えます。

```python
import json
from pathlib import Path

body = json.loads(Path("request.json").read_text())
schema = body["response_format"]["json_schema"]["schema"]
body["messages"][0]["content"] += (
    "\n\nRespond with a single JSON object that conforms to this JSON Schema. Output every property in the order listed under \"properties\", and nothing else:\n"
    + json.dumps(schema, ensure_ascii=False)
)
Path("request-with-schema.json").write_text(json.dumps(body, ensure_ascii=False))
```

:::

## まとめ

この挨拶エージェントで応答が遅れたとき、モデルは挨拶文を書き終えていました。
必須の `note` に進む手前で空白を選び続け、1,024 トークンの上限に達してから途中の JSON を返していました。
`finish_reason` と出力末尾を一緒に見ると、どの項目で何が起きたかを切り分けられます。
