---
title: "vLLM の構造化出力で JSON が閉じずに空白が続く理由"
emoji: "🦅"
type: "tech" # tech: 技術記事 / idea: アイデア
topics: [vllm, jsonschema, llm, adk, xgrammar]
published: false
---

# ADK で `output_schema` を指定するとレスポンスが返らない

Google の [Agent Development Kit（ADK）](https://adk.dev/) でAIエージェントを開発していたときのことです。
Gemini を使っていたときは問題なく JSON が返ってきたのに、vLLM でホストしたモデルに切り替えると、同じ入力を送ってもなかなか応答が返ってこないことがありました。
プロンプトにも、出力に指定したスキーマにも同じものを指定しています。

ADK では、Pydantic のクラスでデータ型を定義して `Agent()` の `output_schema` に渡すと使うことができます。
[ADK のサンプルコード](https://github.com/google/adk-python#quick-start)をもとに、`Greeting` の型を指定して、構造化出力した例が以下になります。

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

`model` に Gemini を指定していたあいだは、このエージェントは問題なく JSON を返していました。
しかし、同じプロンプトと`output_schema`のまま vLLM でホストしたモデルに変えると、同じ入力を送ってもレスポンスが返ってこないことがありました。

# Structured Outputs

冒頭の `output_schema` は、エージェントがどんな形で回答を返すかを指定するための引数です。このようなあらかじめ指定した形式に沿って回答を生成する機能を **構造化出力（Structured Outputs）** と呼びます。2024 年 8 月に [OpenAI が Structured Outputs を導入](https://openai.com/ja-JP/index/introducing-structured-outputs-in-the-api/)し、その後ほかの LLM の API や vLLM などの推論サーバーも対応しました。

JSON Schema は、JSON の構造や値が満たすべき条件を記述するための仕様です。オブジェクトにどんな項目があり、それぞれにどんな値を入れられるかを `properties` で定義し、省略できない項目の名前を `required` に並べます。

ここで区別したいのが、**キーを省略できるかどうか** と、 **値に `null` を指定できるかどうか** です。`required` に含まれるキーは、値に `null` が許されていても必ず出力する必要があります。

LLM は、入力とそこまでに生成した文章をもとに、次のトークンの候補ごとにスコアを計算します。そのスコアをもとにトークンを 1 つ選び、生成した文章の末尾に加える処理を繰り返します。このとき、次のトークンを選ぶ前に、指定した形式に違反する候補を除外する方法を **制約付きデコーディング** と呼びます。具体的には、選べない候補のスコア（logits）を負の無限大（`-inf`）にして、選ばれる確率を 0 にします。この処理をマスクと呼びます。

vLLM では、制約付きデコーディングのバックエンドとして [XGrammar](https://xgrammar.mlc.ai/docs/latest/using_xgrammar/engine_integration.html)、[Guidance](https://github.com/guidance-ai/guidance)、[Outlines](https://github.com/dottxt-ai/outlines) を利用できます。
[既定値は `auto`](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/config/structured_outputs.py) になっており、今回のように JSON Schema を指定すると、vLLM はまず XGrammar で処理できるかを確認します。対応できない場合は、スキーマの内容やトークナイザーに応じて [Guidance や Outlines での処理を試みます](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/sampling_params.py#L1389-L1439)。

![LLMのトークン生成のしくみ](/images/vllm-structured-output-never-end/1_llm_token_generation_works.png)

ここでは XGrammar を使う場合に、リクエストの `messages` と `response_format` がそれぞれどのように使われるかを見ていきます。
`messages` はチャットテンプレートで整形され、モデルの入力になります。一方、XGrammar は `response_format` に指定した JSON Schema を文法に変換し、そこまでに生成されたトークンの列に続けられる候補を判定します。vLLM が次のトークンを 1 つ選ぶと、XGrammar はそのトークンを受け取って文法の状態を更新します。
ここでのポイントは、**スキーマを使って候補を絞っても、スキーマの内容がモデルの読む指示文に含まれるとは限らない**ことです。

![vLLMの構造化出力フローチャート](/images/vllm-structured-output-never-end/2_vllm_structured_output_flowchart.png)

# vLLM でモデルを起動する

まずは、vLLM でモデルを起動します。GPU を割り当てた Cloud Run や NVIDIA GPU を搭載した Linux 環境では、[vLLM コンテナ](https://docs.vllm.ai/en/stable/deployment/docker/)を使えますが、今回は手元の Apple Silicon Mac で検証するため、[vLLM Metal](https://docs.vllm.ai/projects/vllm-metal/en/latest/) を使いました。

今回は、モデルに Gemma 4 E4B を 8 bit に量子化した MLX 版 を使うため、事前にダウンロードしておきます。

```bash
hf download mlx-community/gemma-4-e4b-it-8bit --local-dir /tmp/gemma-4-e4b-it-8bit
```

ダウンロードしたモデルを起動します。

```bash
VLLM_METAL_BACKEND=mlx vllm serve /tmp/gemma-4-e4b-it-8bit \
  --served-model-name gemma-4-e4b \
  --host 127.0.0.1 \
  --port 18297 \
  --language-model-only \
  --max-model-len 1024
```

起動したら、モデルの一覧を確認します。

```bash
curl -fsS http://127.0.0.1:18297/v1/models | jq .
```

先ほどの起動例では `data[].id` に `gemma-4-e4b` が出力されます。

このモデルにプロンプトを送る場合は、次のようにして送ることができます。

```bash
curl http://127.0.0.1:18297/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gemma-4-e4b",
    "messages": [
      {"role": "user", "content": "こんにちは"}
    ]
  }'
```

# curl でレスポンスがないケースを再現

ここからは、構造化出力のレスポンスが返ってこない問題を再現してみます。

挨拶文では、本文の `message` と補足の `note` を返してもらう必要があり、補足がなければ、次のように `null` を入れてほしい場合には、このようにスキーマを指定します。

```json
{ "message": "こんにちは！", "note": null }
```

この形式を `response_format` の JSON Schema で指定します。
`note` の値には `null` を許していますが、`required` に含めているので、キー自体は省略できません。
一方、systemメッセージで指定した項目は `message` だけです。

以下を `request.json` に保存します。`return_token_ids` は後で出力を解析するための指定です。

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

手元では約 62 秒後に次の結果が返りました。末尾の改行は JSON の中で `\n` と表示されます。

```json
{
  "finish_reason": "length",
  "completion_tokens": 1024,
  "tail": "  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n"
}
```

`finish_reason` が `length` なので、出力は上限で打ち切られています。末尾の空白を取り除いてみます。

```bash
jq -r '.choices[0].message.content | sub("[[:space:]]+$"; "")' response.json
```

```text
{
"message": "こんにちは！私はgreeting_agentです。今日はどのようなご用件でしょうか？😊"
```

モデルは挨拶を 23 トークンで書き、`message` の閉じ引用符まで出力しました。そのあとに続いたのは、改行とスペース 2 個の繰り返しです。改行のトークン 501 個と 2 スペースのトークン 500 個が交互に並び、残りの **1,001 トークン（空白 1,501 文字）** を使い切りました。`note` を書く前に、`finish_reason: "length"` で終了しています。

# JSON が閉じないまま空白を出せる仕組み

## XGrammar が許すトークン

この位置で `}` を出すと、必須の `note` が欠けます。実際の出力トークン ID を先頭から XGrammar 0.2.9 に入れ直して、閉じ引用符の直後で次に選べるトークンを調べました。

許可されたトークン ID は 102 個でした。内訳は空白だけのものが 97 個、カンマを含むものが 5 個です。後者にはカンマ単体のほか、空白や引用符とカンマがひとつになったトークンもあります。

同じ位置で、スキーマの `required` から `note` だけを外して比較しました。

| 必須キー          | `}`  | 終了トークン（EOS） | `,`  | 空白だけのトークン |
| ----------------- | ---- | ------------------- | ---- | ------------------ |
| `message`、`note` | 禁止 | 禁止                | 許可 | 97 個              |
| `message` のみ    | 許可 | 禁止                | 許可 | 97 個              |

`note` を省略できると、ここで `}` を出せます。どちらの場合もまだ JSON を閉じていないので、EOS は選べません。

`note` が必須でも、カンマを選べば次の項目に進めます。一方、JSON では値とカンマの間に空白を置けるので、改行を選んでも次の位置でまた改行を選べます。実際に続いた 1,001 トークンはすべて文法に沿っていました。候補の数だけでは、モデルがそれぞれを選ぶ確率まではわかりません。

## 指示文に `note` は含まれていたか

今回使った vLLM 0.35.0 の汎用の Hugging Face レンダラーでは、API の `response_format` に渡したスキーマは XGrammar が参照します。一方、モデルが読むプロンプトには自動で追加されません。[`ChatParams` の `response_format`](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/renderers/params.py#L118-L120) は、API の情報を必要とするレンダラーのためのもので、[チャットテンプレートに渡す引数](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/renderers/params.py#L156-L161)には含まれません。

先ほどの指示文には `note` が登場しません。挨拶だけで指示を満たせても、文法上はまだ JSON を閉じられません。これが空白の繰り返しに関係していると考え、指示文を変えてみました。

# スキーマと出力順を指示文にも書く

[vLLMドキュメントの構造化出力](https://docs.vllm.ai/en/stable/features/structured_outputs/) には以下のようなことが書いてあります。

> While not strictly necessary, normally it's better to indicate in the prompt the JSON schema and how the fields should be populated. This can improve the results notably in most cases.
> （厳密には必須ではありませんが、通常はプロンプトにJSONスキーマと、各フィールドにどのような値を入力すべきかを明記しておく方が良いでしょう。これにより、ほとんどの場合、結果が著しく向上します。）

`response_format` はそのままにして、同じスキーマを 1 行の JSON に変換し、すべての項目を順番に返すように system メッセージに追記します。

```bash
jq '.messages[0].content += ("\n\nRespond with a single JSON object that conforms to this JSON Schema. Output every property in the order listed under \"properties\", and nothing else:\n" + (.response_format.json_schema.schema | tojson))' request.json > with-schema.json

curl -fsS http://127.0.0.1:18297/v1/chat/completions \
  -H 'Content-Type: application/json' \
  --data-binary @with-schema.json > fixed.json

jq '{finish_reason: .choices[0].finish_reason,
     completion_tokens: .usage.completion_tokens,
     result: (.choices[0].message.content | fromjson)}' fixed.json
```

同じ seed 115 で、今度は約 1.6 秒で JSON が完成しました。

```json
{
  "finish_reason": "stop",
  "completion_tokens": 25,
  "result": {
    "message": "こんにちは！どのようなご用件でしょうか？喜んでお手伝いさせていただきますね！",
    "note": null
  }
}
```

# 蔵書検索でも空白は続くのか

挨拶の例では症状が出た seed を選びました。次は seed、temperature、出力上限をリクエストで指定せず、図書館の蔵書検索を試します。

夏目漱石の本を 3 冊、貸出状況とともに提示して「夏目漱石の本で、今借りられるものはありますか？」と尋ねました。貸出可能なのは『こころ』の 1 冊です。書名や著者を配列 `items` に入れ、件数 `total_count`、要約 `summary`、補足 `note` と続くスキーマを用意しました。

:::details 蔵書検索のリクエストと実行手順

以下を `library.json` に保存します。

```json
{
  "model": "gemma-4-e4b",
  "messages": [
    {
      "role": "system",
      "content": "あなたは図書館の蔵書検索アシスタントです。蔵書データをもとに、利用者の質問に答えてください。"
    },
    {
      "role": "user",
      "content": "蔵書データ:\n- 『こころ』夏目漱石、1914年、貸出可\n- 『坊っちゃん』夏目漱石、1906年、貸出中\n- 『三四郎』夏目漱石、1908年、予約あり\n\n質問: 夏目漱石の本で、今借りられるものはありますか？"
    }
  ],
  "response_format": {
    "type": "json_schema",
    "json_schema": {
      "name": "SearchResult",
      "strict": true,
      "schema": {
        "type": "object",
        "properties": {
          "query_type": {
            "type": "string"
          },
          "items": {
            "type": "array",
            "items": {
              "type": "object",
              "properties": {
                "title": {
                  "type": "string"
                },
                "author": {
                  "type": "string"
                },
                "year": {
                  "type": "integer"
                },
                "availability": {
                  "type": "string",
                  "enum": ["available", "checked_out", "reserved"]
                }
              },
              "required": ["title", "author", "year", "availability"],
              "additionalProperties": false
            }
          },
          "total_count": {
            "type": "integer"
          },
          "summary": {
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
            ]
          }
        },
        "required": ["query_type", "items", "total_count", "summary", "note"],
        "additionalProperties": false
      }
    }
  }
}
```

A はこのまま送ります。B では挨拶と同じ指示を加えます。C は A から `note` の定義と必須指定を削除します。

```bash
cp library.json A.json
jq '.messages[0].content += ("\n\nRespond with a single JSON object that conforms to this JSON Schema. Output every property in the order listed under \"properties\", and nothing else:\n" + (.response_format.json_schema.schema | tojson))' library.json > B.json
jq '.response_format.json_schema.schema |= (del(.properties.note) | .required -= ["note"])' library.json > C.json

for condition in A B C; do
  curl -fsS http://127.0.0.1:18297/v1/chat/completions \
    -H 'Content-Type: application/json' \
    --data-binary "@$condition.json" -o "result-$condition.json"
  jq '{finish: .choices[0].finish_reason, tokens: .usage.completion_tokens,
       tail: .choices[0].message.content[-60:]}' "result-$condition.json"
done
```

上のループは各条件を 1 回ずつ実行します。集計時は ABC、BCA、CAB と順序をずらしながら、各条件を 20 回ずつ実行しました。

:::

<!-- results -->

# 補足資料

:::details 閉じ引用符の直後で XGrammar が許すトークンを数える

`response.json` の出力トークン ID を XGrammar に入れ直し、`message` の閉じ引用符の直後で許されるトークンを数えます。vllm-metal に同梱の Python には XGrammar と torch が入っているので、それで実行しました。次のコードを `count_allowed.py` に保存します。

```python
import json
import re
import sys
from pathlib import Path

import torch
import xgrammar as xgr
from transformers import AutoConfig, AutoTokenizer

model_dir = Path(sys.argv[1]).expanduser()  # /tmp/gemma-4-e4b-it-8bit
request = json.loads(Path("request.json").read_text(encoding="utf-8"))
response = json.loads(Path("response.json").read_text(encoding="utf-8"))
schema = request["response_format"]["json_schema"]["schema"]
# note を省略できる場合と比較するには次の行のコメントを外す
# schema["required"] = ["message"]
out_ids = response["choices"][0]["token_ids"]

tok = AutoTokenizer.from_pretrained(model_dir)
vocab_size = AutoConfig.from_pretrained(model_dir).get_text_config().vocab_size
info = xgr.TokenizerInfo.from_huggingface(tok, vocab_size=vocab_size)
compiled = xgr.GrammarCompiler(info).compile_json_schema(
    json.dumps(schema), any_whitespace=True  # vLLM の既定と同じ
)

# message の閉じ引用符まで出力した位置 k を探す
closed = re.compile(r'\s*\{\s*"message"\s*:\s*"(?:[^"\\]|\\.)*"')
k = next(i for i in range(1, len(out_ids) + 1)
         if closed.fullmatch(tok.decode(out_ids[:i])))
print("閉じ引用符までのトークン数:", k)

matcher = xgr.GrammarMatcher(compiled)
for t in out_ids[:k]:
    assert matcher.accept_token(t)

bitmask = xgr.allocate_token_bitmask(1, info.vocab_size)
matcher.fill_next_token_bitmask(bitmask)
logits = torch.zeros(1, info.vocab_size)
xgr.apply_token_bitmask_inplace(logits, bitmask)
allowed = (logits[0] != float("-inf")).nonzero().flatten().tolist()

vocab = info.decoded_vocab
def text(i):
    return vocab[i].decode("utf-8", errors="replace")

whitespace = [i for i in allowed if text(i) and text(i).strip() == ""]
print("許可されたトークン数:", len(allowed))
print("空白だけのトークン数:", len(whitespace))
print("',' を許可:", any(text(i) == "," for i in allowed))
print("'}' を許可:", any(text(i) == "}" for i in allowed))
print("終了トークンを許可:", any(i in allowed for i in info.stop_token_ids))

# 残りの出力もすべて文法に沿っているか
print("残りも受理:", all(matcher.accept_token(t) for t in out_ids[k:]))
```

```bash
/opt/homebrew/opt/vllm-metal/libexec/bin/python3 count_allowed.py /tmp/gemma-4-e4b-it-8bit
```

:::

## 関連する Issue と PR

同じような症状は vLLM の Issue でも報告されています。この問題は今回の環境だけのものではありません。

- [#38696 qwen3.5 when enable response_format json_schema outputs garbled spaces](https://github.com/vllm-project/vllm/issues/38696)
- [#40080 Gemma 4 (31B / 26B-A4B) generates infinite repetition loops, especially with structured output (JSON schema)](https://github.com/vllm-project/vllm/issues/40080)
- [#42110 gemma4 prompts with embedded json requirements AND response_format.json_schema cause timeouts](https://github.com/vllm-project/vllm/issues/42110)
- [#44619 Limit whitespace in JSON schema FSM to prevent runaway whitespace](https://github.com/vllm-project/vllm/pull/44619)（PR）
- [#62723 Pass Cohere v2 response_format to the prompt renderer](https://github.com/vllm-project/vllm/pull/62723)（PR）
- [#67820 Render response_format in the DeepSeek V4/V4.1 prompt like the reference encoder](https://github.com/vllm-project/vllm/pull/67820)（PR）
- [vLLM のドキュメント：Structured Outputs](https://docs.vllm.ai/en/v0.34.0/features/structured_outputs/)（スキーマをプロンプトにも示す Tip）

# まとめ

構造化出力の応答に時間がかかるときは、まず `finish_reason` と出力の末尾を一緒に確認してみてください。`length` で終わり、改行とスペースばかりが並んでいたら、空白を取り除くとどの項目まで書けていたかがわかります。

今回の Gemma 4 E4B では、`response_format` に渡したスキーマを指示文にも書き、すべての項目を順番に出力するように伝えると、途中で止まっていた挨拶が完成しました。`max_tokens` で出力量に上限を設けておくと、繰り返しが起きたときの待ち時間も抑えられます。
