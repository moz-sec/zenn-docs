---
title: "vLLM の構造化出力で JSON が閉じずに空白が続く原因と対策"
emoji: "🦅"
type: "tech" # tech: 技術記事 / idea: アイデア
topics: [vllm, jsonschema, llm, adk, xgrammar]
published: false
---

# ADK で `output_schema` を指定するとレスポンスが返らない

Google の [Agent Development Kit（ADK）](https://adk.dev/) でAIエージェントを開発していたときのことです。
Gemini を使っていたときは問題なく JSON が返ってきたのに、Agent Platform にデプロイした vLLM コンテナでホストしているモデルに切り替えると、同じ入力を送ってもなかなか応答が返ってこず、フロントエンドでエラーになることがありました。
プロンプトと `output_schema` は、Gemini を使っていたときから変えていません。

ADK では、Pydantic のクラスでデータ型を定義して `Agent()` の `output_schema` に渡すと、構造化出力を使えます。
[ADK のサンプルコード](https://github.com/google/adk-python#quick-start)をもとに、`Greeting` の型を指定して、構造化出力した例が以下になります。

```python
from google.adk import Agent
from pydantic import BaseModel

class Greeting(BaseModel):
    message: str
    note: str | None

root_agent = Agent(
    name="greeting_agent",
    model="gemini-3.5-flash",
    instruction="Greet the user warmly in the message field.",
    output_schema=Greeting,
)
```

そこで、vLLM に直接リクエストを送って、何が起きているのかを調べてみました。

# 構造化出力（Structured Outputs）

冒頭の `output_schema` は、エージェントがどんな形で回答を返すかを指定するための引数です。このようなあらかじめ指定した形式に沿って回答を生成する機能を **構造化出力（Structured Outputs）** と呼びます。2024 年 8 月に [OpenAI が Structured Outputs を導入](https://openai.com/ja-JP/index/introducing-structured-outputs-in-the-api/)し、その後ほかの LLM の API や vLLM などの推論サーバーも対応しました。

JSON Schema は、JSON の構造や値が満たすべき条件を記述するための仕様です。オブジェクトにどんな項目があり、それぞれにどんな値を入れられるかを `properties` で定義し、省略できない項目の名前を `required` に並べます。

例えば、挨拶の本文を表す `message` と補足の `note` を必ず返し、補足がなければ `null` を入れるとします。

```json
{
  "message": "こんにちは！",
  "note": null
}
```

この条件を JSON Schema で表すと、次のようになります。

```json
{
  "type": "object",
  "properties": {
    "message": { "type": "string" },
    "note": { "type": ["string", "null"] }
  },
  "required": ["message", "note"]
}
```

ここで区別したいのが、**キーを省略できるかどうか**と、**値に `null` を指定できるかどうか**です。`note` の値には `null` を指定できますが、`required` に `note` が含まれているので、`{"message": "こんにちは！"}` だけではこのスキーマを満たしません。

vLLM の OpenAI 互換 API では、`response_format` の `type` に `json_schema` を指定し、回答の形式を JSON Schema で定義できます。

# curl で問題を再現する

冒頭の挨拶の例を ADK を使わずに curl で試したところ、すべて正常にレスポンスが返ってきて、問題を再現できませんでした。そこで、構造化出力を少し複雑にして、同じ症状を再現できた図書館の蔵書検索を例に見ていきます。

## 検証環境

GPU を割り当てた Cloud Run や NVIDIA GPU を搭載した Linux 環境では、[vLLM コンテナ](https://docs.vllm.ai/en/stable/deployment/docker/)を使えますが、今回は手元の Apple Silicon Mac で検証するため、[vLLM Metal](https://docs.vllm.ai/projects/vllm-metal/en/latest/) を使いました。

モデルには Gemma 4 E4B を 8 bit に量子化した MLX 版を使いました。起動時に `--max-model-len 1024` を指定し、入力と出力を合わせた上限を 1,024 トークンにしています。リクエストでは temperature と seed を指定していないので、同じ手順でも件数は変わることがあります。

検証に使ったバージョンは次のとおりです。

| ソフトウェア | バージョン | 用途                                                |
| ------------ | ---------- | --------------------------------------------------- |
| vLLM         | 0.35.0     | モデルのホスト                                      |
| XGrammar     | 0.2.9      | 許可されるトークンの確認（Python から直接呼び出し） |
| ADK          | 2.15.1     | エージェントの実装                                  |
| LiteLLM      | 1.109.5    | ADK から vLLM への接続                              |

:::details モデルのダウンロードと vLLM の起動・動作確認

まず、モデルをダウンロードします。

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

`data[].id` に `gemma-4-e4b` が出力されます。

このモデルにプロンプトを送る場合は、次のようにして送ることができます。

```bash
curl -fsS http://127.0.0.1:18297/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gemma-4-e4b",
    "messages": [
      {"role": "user", "content": "こんにちは"}
    ]
  }' | jq .
```

`choices[].message` にモデルの応答メッセージが出力されます。

:::

## 蔵書検索の結果を構造化出力する

夏目漱石の本を 3 冊、貸出状況とともにモデルに渡し、「夏目漱石の本で、今借りられるものはありますか？」と尋ねます。期待する出力は次のような JSON です。

```json
{
  "query_type": "search",
  "items": [
    {
      "title": "こころ",
      "author": "夏目漱石",
      "year": 1914,
      "availability": "available"
    }
  ],
  "total_count": 1,
  "summary": "夏目漱石の作品で、現在貸出可能なのは『こころ』です。",
  "note": null
}
```

`summary` まで読めば、今借りられる本が『こころ』の 1 冊だとわかります。ただし、スキーマでは補足の `note` も `required` に含めています。補足がなければ `null` を指定できますが、キー自体は省略できません。

まずは `response_format` だけにスキーマを指定します。システムプロンプトでは蔵書データをもとに質問に答えるように指示し、出力する項目については触れません。これを `request.json` に保存しておきます。

:::details request.json の全文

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

:::

この `request.json` を条件 A として、リクエストを 20 回送り、`finish_reason` を集計します。モデルが返す JSON レスポンスには所要時間が含まれていないので、[curl の `-w` オプション](https://curl.se/docs/manpage.html#-w)で `%{time_total}` を出力します。リクエストの開始からレスポンスを受け取り終えるまでの時間を、レスポンスの JSON とは別に `.time` ファイルに保存します。

```bash
send_request() {
  curl -fsS http://127.0.0.1:18297/v1/chat/completions \
    -H 'Content-Type: application/json' \
    --data-binary "@$1" -o "$2" \
    -w '%{time_total}\n' > "${2%.json}.time"
}

for i in {1..20}; do
  send_request request.json "A-$i.json"
done

jq -r '.choices[0].finish_reason' A-*.json | sort | uniq -c
```

## レスポンスの中身を確認する

20 回のうち 3 回は最後まで生成できたものの、残りの 17 回は `length` で、出力が上限に達していました。

```text
    17 length
     3 stop
```

vLLM の起動時に `--max-model-len 1024` を指定したので、入力と出力を合わせた上限は 1,024 トークンです。果たして、そんなに長いレスポンスを返していたのでしょうか。
レスポンスを受け取り終えるまでに 60 秒かかっていた A-2.json の出力トークン数と出力を確認します。

```bash
jq '{finish_reason: .choices[0].finish_reason,
    completion_tokens: .usage.completion_tokens,
    content: .choices[0].message.content}' A-2.json
```

```json
{
  "finish_reason": "length",
  "completion_tokens": 902,
  "content": "{\n  \"query_type\": \"available_books\",\n  \"items\": [\n    {\n      \"title\": \"こころ\",\n      \"author\": \"夏目漱石\",\n      \"year\": 1914,\n      \"availability\": \"available\"\n    }\n  ],\n  \"total_count\": 1\n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  \n  "
}
```

`.choices[].message.content` の末尾には改行とスペースが並んでいます。空白を取り除くと、どこまで書けていたかがわかります。

```bash
jq -r '.choices[0].message.content | sub("[[:space:]]+$"; "")' A-2.json
```

```text
{
  "query_type": "available_books",
  "items": [
    {
      "title": "こころ",
      "author": "夏目漱石",
      "year": 1914,
      "availability": "available"
    }
  ],
  "total_count": 1
```

`total_count` の値に `1` を出力したあと、改行とスペースが続いています。`summary` と `note` はどちらも必須の項目ですが、出力の 902 トークンを使い切るまで、次の項目に進めませんでした。

今回は上限を 1,024 トークンにしたので、途中で打ち切られた JSON が 60 秒ほどで返ってきました。一方、冒頭の環境では `--max-model-len` を指定していませんでした。この場合、[vLLM はモデルの設定からコンテキスト長を決めます](https://docs.vllm.ai/en/stable/configuration/engine_args/#-max-model-len)。その上限が 1,024 トークンよりはるかに大きいと、空白の生成も長く続くので、打ち切られた JSON が返ってくる前にフロントエンドでエラーになったと考えられます。

# vLLM の構造化出力の仕組み

なぜ、`summary` や `note` を出力せずに、改行とスペースを繰り返してしまうのでしょうか。これを理解するために、vLLM がどのように構造化出力を実現しているのかを見ていきます。

## LLM がトークンを生成する仕組み

LLM は、入力とそこまでに生成した文章をもとに、次のトークンの候補ごとにスコアを計算します。そのスコアをもとにトークンを 1 つ選び、生成した文章の末尾に加える処理を繰り返します。

![LLMのトークン生成のしくみ](/images/vllm-structured-output-never-end/1_llm_token_generation_works.png)

## 制約付きデコーディング

次のトークンを選ぶ前に、指定した形式に違反する候補を除外する方法を **制約付きデコーディング** と呼びます。具体的には、選べない候補のスコア（logits）を負の無限大（`-inf`）にして、選ばれる確率を 0 にします。この処理をマスクと呼びます。

## vLLM と XGrammar

vLLM では、制約付きデコーディングのバックエンドとして [XGrammar](https://xgrammar.mlc.ai/docs/latest/using_xgrammar/engine_integration.html)、[Guidance](https://github.com/guidance-ai/guidance)、[Outlines](https://github.com/dottxt-ai/outlines) を利用できます。[デフォルト値は `auto`](https://docs.vllm.ai/en/stable/api/vllm/config/structured_outputs/#vllm.config.structured_outputs.StructuredOutputsConfig.backend) になっており、今回のように JSON Schema を指定すると、vLLM はまず XGrammar で処理できるかを確認します。対応できない場合は、スキーマの内容やトークナイザーに応じて Guidance や Outlines での処理を試みます。

ここでは XGrammar を使う場合に、リクエストの `messages` と `response_format` がそれぞれどのように使われるかを見ていきます。`messages` はチャットテンプレートで整形され、モデルの入力になります。一方、XGrammar は `response_format` に指定した JSON Schema を文法に変換し、そこまでに生成されたトークンの列に続けられる候補を判定します。vLLM が次のトークンを 1 つ選ぶと、XGrammar はそのトークンを受け取って文法の状態を更新します。
`messages` と `response_format` では使われる箇所が異なるため、**スキーマを使ってトークンの候補を絞っても、スキーマの内容がモデルの読む指示文に含まれるとは限りません**。

![vLLMの構造化出力フローチャート](/images/vllm-structured-output-never-end/2_vllm_structured_output_flowchart.png)

# JSON が閉じないまま空白が続く理由

## XGrammar が許可しているトークンを調べる

先ほどの `\n` が続いていたレスポンスでは、`"total_count": 1` のあとに XGrammar はどのトークンを許していたのでしょうか。

XGrammar は Python から直接呼び出せます。今回は、保存しておいたリクエストとレスポンスを使って、生成途中の文法の状態を再現しました。

1. `request.json` の `response_format.json_schema.schema` と Gemma 4 のトークナイザーを使い、`GrammarCompiler` で JSON Schema を文法に変換します。
2. レスポンスの `choices[0].message.content` から末尾の空白を取り除きます。JSON が閉じていない状態のまま、この文字列を [`GrammarMatcher.accept_string()`](https://xgrammar.mlc.ai/docs/latest/api/python/grammar_matcher.html#xgrammar.GrammarMatcher.accept_string) に渡し、数字の `1` を読み終えた位置まで文法の状態を進めます。
3. `fill_next_token_bitmask()` で、次に選べるトークンを示すビットマスクを取得します。改行とスペース 2 個を末尾に加えた文字列でも同じ手順を繰り返し、空白を出力する前後で候補がどう変わるかを比べます。

全トークンのスコアを 0 にした配列にマスクを適用しました。禁止されたトークンのスコアだけが `-inf` になるので、0 のまま残ったトークンが次に選べる候補です。ここでわかるのは**文法上どのトークンを選べるか**までで、モデルが各トークンを選ぶ確率はわかりません。

:::details 検証に使った Python コード（count_allowed.py）

`"total_count": 1` のあとに空白が続いた応答を選び、`failed.json` として保存します。今回の例では `cp A-2.json failed.json` で用意できます。

```python
import json
from pathlib import Path

import torch
import xgrammar as xgr
from transformers import AutoConfig, AutoTokenizer

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

schema = load("request.json")["response_format"]["json_schema"]["schema"]
prefix = load("failed.json")["choices"][0]["message"]["content"].rstrip()
assert list(json.loads(prefix + "}"))[-1] == "total_count"

model = "/tmp/gemma-4-e4b-it-8bit"
tok = AutoTokenizer.from_pretrained(model)
size = AutoConfig.from_pretrained(model).get_text_config().vocab_size
info = xgr.TokenizerInfo.from_huggingface(tok, vocab_size=size)
compiler = xgr.GrammarCompiler(info)
vocab = info.decoded_vocab

def inspect_next(prefix):
    grammar = compiler.compile_json_schema(json.dumps(schema), any_whitespace=True)
    matcher = xgr.GrammarMatcher(grammar)
    assert matcher.accept_string(prefix)
    mask = xgr.allocate_token_bitmask(1, size)
    matcher.fill_next_token_bitmask(mask)
    logits = torch.zeros(1, size)
    xgr.apply_token_bitmask_inplace(logits, mask)
    ids = (logits[0] != float("-inf")).nonzero().flatten().tolist()
    tokens = [vocab[i] for i in ids]
    print("候補", len(ids), "空白", sum(bool(t) and not t.strip() for t in tokens),
          "カンマを含む", sum(b"," in t for t in tokens),
          "改行単体", b"\n" in tokens, "スペース 2 個", b"  " in tokens,
          "カンマ単体", b"," in tokens, "閉じ括弧", b"}" in tokens,
          "EOS", any(i in ids for i in info.stop_token_ids))

inspect_next(prefix)
inspect_next(prefix + "\n  ")
```

:::

![検証用プログラムフローチャート](/images/vllm-structured-output-never-end/3_organizing_initial_score_array.png)

実行結果を見ると、**改行とスペースを出力したあとも、次の候補にまた改行が残っていました**。

`"total_count": 1` の直後なら、さらに数字を続けて `10` などの整数にすることもできます。改行を入れると数値は `1` で確定しますが、JSON では値とカンマの間にいくつでも空白や改行を入れられます。例えば、次のようにカンマを別の行に書いても、JSON として正しく読み取れます。

```json
{
  "total_count": 1,

  "summary": "現在借りられる本は1冊です。",
  "note": null
}
```

今回のスキーマでは、`total_count` まで書いた時点で、必須の `summary` と `note` が残っています。ここで `}` を出して JSON を閉じることはできません。カンマを選べば次の項目に進めますが、**何度改行しても、文法上はカンマを待っている状態のままです。**

```mermaid
flowchart LR
    A["total_count に 1 を出力"] -->|改行| B["カンマを待つ"]
    B -->|改行・スペース| B
    B -->|カンマ| C["summary の生成へ"]
    A -->|カンマ| C
```

実際に、改行の前後で XGrammar が許可したトークンを比べてみます。

| 調べた位置                                        | 改行（`\n`） | 半角スペース 2 個 | `,`  | `}`  | 終了トークン（EOS） |
| ------------------------------------------------- | ------------ | ----------------- | ---- | ---- | ------------------- |
| `1` の直後                                        | 許可         | 許可              | 許可 | 禁止 | 禁止                |
| `1` のあとに改行と半角スペース 2 個を出力した直後 | **許可**     | **許可**          | 許可 | 禁止 | 禁止                |

改行とスペースを出力したあとも、引き続き改行とスペースが許可されています。つまり、モデルがカンマを選ぶまで、何度でも改行やスペースを出力できます。

## モデルは JSON Schema を認識していないのか

vLLM の汎用の Hugging Face レンダラーでは、API の `response_format` に渡したスキーマは XGrammar が参照します。一方、モデルが読むプロンプトには自動で追加されません。[`ChatParams` の `response_format`](https://docs.vllm.ai/en/stable/api/vllm/renderers/params/#vllm.renderers.params.ChatParams.response_format) は、API の情報を必要とするレンダラーのためのもので、[チャットテンプレートに渡す引数](https://docs.vllm.ai/en/stable/api/vllm/renderers/params/#vllm.renderers.params.ChatParams.get_apply_chat_template_kwargs)には含まれません。

蔵書検索の結果を見てみると、`items` には『こころ』が入り、`total_count` には `1` が入っています。これで「今借りられるものはありますか？」という質問には答えられています。一方、指示文には、このあとに `summary` と `note` も書く必要があるとは書かれていません。

モデルはここで回答を終えようとしたものの、`}` を選べずに空白を出し続けたのかもしれません。マスクをかける前のスコアは記録していないため、モデルが実際にどのトークンを最も高く評価していたかはわかりません。

# JSON の項目間の空白を禁止する

[vLLM の Issue #40080](https://github.com/vllm-project/vllm/issues/40080#issuecomment-4400475008) には、Gemma 4 31B で `disable_any_whitespace` を `true` にすると繰り返しが解消したという報告があります。

[`disable_any_whitespace` のデフォルト値は `false`](https://docs.vllm.ai/en/stable/api/vllm/config/structured_outputs/#vllm.config.structured_outputs.StructuredOutputsConfig.disable_any_whitespace) になっています。`true` にすると、JSON の整形に使う空白や改行を入れられなくなります。例えば、条件 A で空白が続いた `"total_count":1` の直後では、次の項目に進むカンマの前に改行を挟めなくなります。文字列の値に含まれる空白は引き続き使えます。

vLLM 0.35.0 で `disable_any_whitespace` を有効にするには、`backend` に `xgrammar` または `guidance` を明示する必要があります。`backend` を省略するとデフォルトの `auto` が使われ、起動時の設定チェックでエラーになります。そこで、今回は起動コマンドに `--structured-outputs-config` を追加し、バックエンドに XGrammar を指定して vLLM を再起動します。

```bash
VLLM_METAL_BACKEND=mlx vllm serve /tmp/gemma-4-e4b-it-8bit \
  --served-model-name gemma-4-e4b \
  --host 127.0.0.1 \
  --port 18297 \
  --language-model-only \
  --max-model-len 1024 \
  --structured-outputs-config '{"backend":"xgrammar","disable_any_whitespace":true}'
```

起動が完了したら、条件 A と同じ `request.json` を 20 回送ります。

```bash
send_request() {
  curl -fsS http://127.0.0.1:18297/v1/chat/completions \
    -H 'Content-Type: application/json' \
    --data-binary "@$1" -o "$2" \
    -w '%{time_total}\n' > "${2%.json}.time"
}

for i in {1..20}; do
  send_request request.json "B-$i.json"
done

jq -r '.choices[0].finish_reason' B-*.json | sort | uniq -c
```

20 回のうち 17 回は最後まで生成してレスポンスを返したものの、残りの 3 回は `length` で、生成が上限に達していました。

```text
     3 length
    17 stop
```

上限に達したレスポンスを確認すると、今度は **`summary` の文字列の中で `*` と空白が繰り返されていました** 。文字列の中ではどちらも使えるため、`disable_any_whitespace` を有効にしても、この繰り返しは防げません。

:::details 条件 B で生成が打ち切られたレスポンスの例

```json
{
  "id": "chatcmpl-b2da6faaa7907462",
  "object": "chat.completion",
  "created": 1797769683,
  "model": "gemma-4-e4b",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": "{\"query_type\":\", \",\"items\":[{\"title\":\", \",\"author\":\", \",\"year\":1914,\"availability\":\"available\"}],\"total_count\":1,\"summary\":\"はい、『こころ』は今お借りいただけます。あなたはどのような内容の本をお探しですか？もしよろしければ、他の作家やジャンルの本もお探ししますので、お気軽にお申し付けください。`} 蔵書検索の結果、夏目漱石の作品で現在貸し出し可能なのは**『こころ』**（1914年刊）です。こちらはいかがでしょうか？他に何かお探しの本はございますか？ いただいた情報から、他の条件（例：特定のテーマ、別の作家など）でお探しすることも可能です。} * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * *",
        "refusal": null,
        "audio": null,
        "function_call": null,
        "reasoning": null
      },
      "logprobs": null,
      "finish_reason": "length",
      "stop_reason": null,
      "token_ids": null,
      "routed_experts": null,
      "weight_versions": null
    }
  ],
  "service_tier": null,
  "system_fingerprint": "vllm-0.35.0-34648eef",
  "usage": {
    "prompt_tokens": 122,
    "total_tokens": 1024,
    "completion_tokens": 902,
    "completion_tokens_details": null
  },
  "prompt_logprobs": null,
  "prompt_token_ids": null,
  "prompt_text": null,
  "kv_transfer_params": null,
  "ec_transfer_params": null,
  "metrics": null
}
```

:::

# スキーマをプロンプトにも含める

先ほど確認したように、`response_format` のスキーマはモデルの読むプロンプトに自動で追加されません。では、プロンプトにもスキーマを書いてみるとどうでしょうか。

[vLLM の Structured Outputs のドキュメント](https://docs.vllm.ai/en/stable/features/structured_outputs/) には、プロンプトにも JSON Schema と各項目の埋め方を書くことが推奨されています。

> While not strictly necessary, normally it's better to indicate in the prompt the JSON schema and how the fields should be populated. This can improve the results notably in most cases.
> （厳密には必須ではありませんが、通常はプロンプトにJSONスキーマと、各フィールドにどのような値を入力すべきかを明記しておく方が良いでしょう。これにより、ほとんどの場合、結果が著しく向上します。）

条件 C として、`response_format` と同じ JSON Schema をシステムプロンプトの末尾に追加し、`properties` に並んだ順に全項目を出力するように指示します。これで、`total_count` のあとに `summary` と `note` が必要なこともモデルに伝わります。

サーバーの設定を条件 A と同じに戻して再起動し、`request.json` から `C.json` を作ります。

```bash
VLLM_METAL_BACKEND=mlx vllm serve /tmp/gemma-4-e4b-it-8bit \
  --served-model-name gemma-4-e4b \
  --host 127.0.0.1 \
  --port 18297 \
  --language-model-only \
  --max-model-len 1024
```

```bash
jq '.messages[0].content += (
  "\n\nこのJSONスキーマに準拠した単一のJSONオブジェクトを返してください。「properties」に列挙されている順序で、すべてのプロパティを出力し、それ以外は何も出力しないでください。\n"
  + (.response_format.json_schema.schema | tojson)
)' request.json > C.json
```

:::details C.json の抜粋（システムプロンプトに追加したスキーマ）

```jsonc
{
  "model": "gemma-4-e4b",
  "messages": [
    {
      "role": "system",
      "content": "あなたは図書館の蔵書検索アシスタントです。蔵書データをもとに、利用者の質問に答えてください。\n\nこのJSONスキーマに準拠した単一のJSONオブジェクトを返してください。「properties」に列挙されている順序で、すべてのプロパティを出力し、それ以外は何も出力しないでください。\n{\"type\":\"object\",\"properties\":{\"query_type\":{\"type\":\"string\"},\"items\":{\"type\":\"array\",\"items\":{\"type\":\"object\",\"properties\":{\"title\":{\"type\":\"string\"},\"author\":{\"type\":\"string\"},\"year\":{\"type\":\"integer\"},\"availability\":{\"type\":\"string\",\"enum\":[\"available\",\"checked_out\",\"reserved\"]}},\"required\":[\"title\",\"author\",\"year\",\"availability\"],\"additionalProperties\":false}},\"total_count\":{\"type\":\"integer\"},\"summary\":{\"type\":\"string\"},\"note\":{\"anyOf\":[{\"type\":\"string\"},{\"type\":\"null\"}]}},\"required\":[\"query_type\",\"items\",\"total_count\",\"summary\",\"note\"],\"additionalProperties\":false}",
    },
    {
      "role": "user",
      "content": "蔵書データ:\n- 『こころ』夏目漱石、1914年、貸出可\n- 『坊っちゃん』夏目漱石、1906年、貸出中\n- 『三四郎』夏目漱石、1908年、予約あり\n\n質問: 夏目漱石の本で、今借りられるものはありますか？",
    },
  ],
  "response_format": {
    // 省略
  },
}
```

:::

先ほどと同様にリクエストを 20 回送信して、`finish_reason` を集計します。

```bash
send_request() {
  curl -fsS http://127.0.0.1:18297/v1/chat/completions \
    -H 'Content-Type: application/json' \
    --data-binary "@$1" -o "$2" \
    -w '%{time_total}\n' > "${2%.json}.time"
}

for i in {1..20}; do
  send_request C.json "C-$i.json"
done

jq -r '.choices[0].finish_reason' C-*.json | sort | uniq -c
```

この方法では、20 回すべてで `finish_reason` が `stop` になりました。

```text
    20 stop
```

## ADK でスキーマをプロンプトに含めるには

冒頭の `Greeting` に戻って、条件 C と同じようにスキーマを指示文に追加してみます。ここでは ADK の `LiteLlm` を使って、手元の vLLM に接続します。

:::message
この方法は、vLLM のようにスキーマがプロンプトに自動で追加されない接続先で使ってください。Gemini では、スキーマをプロンプトに重ねて書くと出力の品質が下がる可能性があります（[後述](#gemini-と-vllm-でのスキーマの扱いの違い)）。
:::

`note` にはデフォルト値を設定していないので、Pydantic が生成するスキーマでも `required` に含まれます。

### `instruction` に直接書く

出力形式があらかじめ決まっている場合は、Pydantic の `model_json_schema()` で取得したスキーマを `instruction` に追加できます。

```python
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
```

### `before_model_callback` で追加する

複数のエージェントで同じ処理を使いたい場合は、[ADK の `before_model_callback`](https://adk.dev/callbacks/types-of-callbacks/) でモデルを呼び出す直前にスキーマを追加できます。先ほどの `model` と `Greeting` を使い、`root_agent` の定義を次のように置き換えます。`output_schema` に指定したクラスは `llm_request.config.response_schema` から取得できるので、ここでスキーマに変換します。

```python
def add_schema_instruction(callback_context, llm_request):
    schema = llm_request.config.response_schema
    if schema is None:
        return

    llm_request.append_instructions([
        "次の JSON Schema に従い、properties の順にすべての項目を含む "
        "JSON オブジェクトを 1 つだけ返してください。\n"
        + json.dumps(schema.model_json_schema(), ensure_ascii=False)
    ])


root_agent = Agent(
    name="greeting_agent",
    model=model,
    instruction="message に挨拶を書いてください。補足がなければ note は null にしてください。",
    output_schema=Greeting,
    before_model_callback=add_schema_instruction,
)
```

どちらも `output_schema` はそのまま指定します。これで、`response_format` による制約を維持しながら、モデルにも必須項目と出力順を伝えられます。`before_model_callback` を共通の処理にする場合も、設定するのは vLLM に接続するエージェントだけにします。

# Gemini と vLLM でのスキーマの扱いの違い

冒頭の ADK で作ったエージェントの話に戻ります。プロンプトも `output_schema` も変えず、接続先を Gemini から Agent Platform 上の vLLM コンテナに切り替えただけで、なぜ応答がなかなか返ってこなくなったのでしょうか。

[Google Cloud の構造化出力のドキュメント](https://docs.cloud.google.com/gemini/platform/models/capabilities/control-generated-output)には、Gemini は回答を生成するときに、スキーマに指定された項目名と説明を使うと書かれています。スキーマのサイズも入力トークンの上限に算入されるそうです。さらに、スキーマは `responseSchema` にだけ指定し、プロンプトに重ねて書くと出力の品質が下がる可能性があると説明されています。

一方、vLLM では、`response_format` のスキーマは XGrammar が次のトークンを制限するために使い、モデルが読むプロンプトには自動で追加されませんでした。プロンプトにもスキーマと出力順を書いた条件 C ではすべて最後まで生成できたことから、この違いが冒頭の現象にも関係していたと推察しています。

# まとめ

vLLM の構造化出力で JSON が閉じずに空白が続いていたのは、**`response_format` のスキーマがモデルの読むプロンプトには自動で含まれないこと** と **JSON の文法上、カンマの前に何度でも空白や改行を入れられること** が重なったためと考えられます。

必須項目が残っているため `}` や終了トークンは XGrammar によって禁止される一方、改行やスペースは許可され続けます。その結果、JSON を閉じられないまま、次の項目にも進まず、上限トークンまで空白を出力し続けていました。

今回の 3 条件（各 20 回）の検証結果は次のとおりです。`finish_reason` を集計したもので、回答内容の正しさは含みません。

| 条件 | 設定・工夫                                   | 生成完了 (`stop`) | 上限到達 (`length`) | 備考                                                       |
| :--- | :------------------------------------------- | :---------------: | :-----------------: | :--------------------------------------------------------- |
| A    | `response_format` のみ指定（デフォルト）     |       3 回        |        17 回        | 必須項目の手前で改行と空白がループ                         |
| B    | `disable_any_whitespace: true` を追加        |       17 回       |        3 回         | 空白ループは減るが、文字列内で別の繰り返しや値の崩れが発生 |
| C    | システムプロンプトにもスキーマと出力順を明記 |       20 回       |        0 回         | すべて最後まで生成                                         |

`disable_any_whitespace` は空白の繰り返しを抑えるのに有効ですが、モデルが「次にどの項目を書くべきか」を把握していない状態自体は変わりません。

vLLM でホストしたモデルで構造化出力を使うときは、**`response_format`（`output_schema`）で出力を制約するだけでなく、プロンプトにも JSON Schema や出力順を明記しておく**のが良さそうです。特に、Gemini などのクラウド API から vLLM 上のモデルへ切り替えたときにレスポンスが返らなくなった場合は、まず `finish_reason` とプロンプトにスキーマが含まれているかを確認してみてください。

# 補足：ほかのモデルでの報告と vLLM への提案

今回の現象は Gemma 4 に限ったものではなく、ほかのモデルでも同様の報告が上がっています。vLLM リポジトリでも、本編で試した「空白を制限するアプローチ（条件 B）」と「スキーマをプロンプトに含めるアプローチ（条件 C）」のそれぞれについて、サーバー側で対処する提案が進められています。

## 1. 連続する空白に上限を設ける案（条件 B の発展）

条件 B では `disable_any_whitespace: true` を指定し、JSON の項目間に空白を入れられないようにしました。これに対し、整形に必要な改行やスペースは許しつつ、空白が延々と続くのを防ぐアプローチが提案されています。

[vLLM の Issue #38696](https://github.com/vllm-project/vllm/issues/38696) には、Qwen3.5-9B で `response_format` に JSON Schema を指定すると大量の空白が出力されるという報告があります。これを受けて、[vLLM の PR #44619](https://github.com/vllm-project/vllm/pull/44619) では、XGrammar に `max_whitespace_cnt` を渡し、JSON の項目間などで連続できる空白文字の数に上限を設ける変更が提案されています。これは Qwen に限らず、vLLM の XGrammar バックエンド全体に対する変更です。

この提案でのデフォルト値は `8` です。今回の蔵書検索の例で考えると、`"total_count": 1` のあとに改行とスペース 2 個（計 3 文字）といった通常のインデントは許容されますが、空白が 8 文字に達するとそれ以上は続けられなくなり、次の項目に進むカンマが必要になります。

ただし、上限の対象になるのはあくまで JSON の整形に使う空白だけです。条件 B で見られたような、`summary` の文字列の値の中で `*` と空白を繰り返すケースは対象外になります。

## 2. vLLM 側でスキーマをプロンプトに含める案（条件 C の発展）

条件 C では、クライアント側でシステムプロンプトにスキーマを追記しました。vLLM の汎用的な Hugging Face レンダラーでは `response_format` がチャットテンプレートに自動で渡されませんが、モデル固有のレンダラーやエンドポイント側で `response_format` をプロンプトに反映する提案も出ています。

例えば、Cohere 向けの [vLLM の PR #62723](https://github.com/vllm-project/vllm/pull/62723) では、`/cohere/v2/chat` で受け取った `response_format` を、プロンプトを組み立てる処理に渡す変更が提案されています。出力が JSON に制約されているにもかかわらず、モデルが読むプロンプトは通常のリクエストと変わらないという問題を解消する狙いがあります。また、DeepSeek V4 / V4.1 向けの [vLLM の PR #67820](https://github.com/vllm-project/vllm/pull/67820) でも、モデルに同梱されている参照実装に合わせ、`response_format` の内容をシステムメッセージに含める変更が提案されています。

将来的にはモデルやレンダラー側で吸収される可能性はありますが、現状では汎用的に期待できる動作ではないため、クライアント側でプロンプトにスキーマを明記しておくのが良さそうです。
