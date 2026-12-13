---
title: "vLLM の構造化出力で JSON が閉じずに空白が続く理由"
emoji: "🦅"
type: "tech" # tech: 技術記事 / idea: アイデア
topics: [vllm, jsonschema, llm, adk, xgrammar]
published: false
---

<!--
TODO（公開前に確認・追記するもの）
- 「ADK で実行したときの症状」の節の実行結果
- 起動直後の「こんにちは！」の応答例
- スキーマを追記したときの 30 トークンの JSON
- 閉じ引用符の直後の logprobs の表
- Mac で 1,024 トークンを生成するのにかかった秒数
- 必須項目を増やしたスキーマでの計測（任意）
- 空白だけのトークン 97 種を、この環境で数え直した値か
- 空白の内訳（改行 501 個と 2 スペース 500 個）をトークン ID で確かめる
- LiteLLM の版
- ADK で seed を指定した方法が、記事のコードと同じか
- gemini-3.5-flash というモデル名が実在するか
-->

# ADK で `output_schema` を指定するとレスポンスが返らない

Google の [Agent Development Kit（ADK）](https://adk.dev/) を使うと、自分のエージェントを構築することができます。
LLM には、**構造化出力（Structured Output）** という機能があり、出力する JSON の形をスキーマで決めておき、モデルにその形を強制させることができます。
2024 年 8 月に [OpenAI が Structured Outputs を導入](https://openai.com/ja-JP/index/introducing-structured-outputs-in-the-api/)し、その後ほかの LLM の API や vLLM などの推論サーバーも対応しました。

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

そこで、この原因について調査しました。

# vLLM でモデルを起動する

GPU を割り当てた Cloud Run や、NVIDIA GPU を搭載した Linux 環境では、[vLLM コンテナ](https://docs.vllm.ai/en/stable/deployment/docker/)を使えます。今回は手元の Apple Silicon Mac で検証するため、[vLLM Metal](https://docs.vllm.ai/projects/vllm-metal/en/latest/) を使いました。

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
  --max-model-len 2048 \
```

起動したら、モデルの一覧を確認します。

```bash
curl -fsS http://127.0.0.1:18297/v1/models
```

先ほどの起動例では `data[].id` に `gemma-4-e4b` が表示されます。

そこで、この名前を `model` に指定して、まずは「こんにちは！」と送ってみます。

```bash
curl -fsS http://127.0.0.1:18297/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "gemma-4-e4b",
    "messages": [{"role": "user", "content": "こんにちは！"}],
    "max_tokens": 128
  }' | jq -r '.choices[0].message.content'
```

<!-- TODO: 実際の出力に置き換える -->

```text
（ここに応答例）
```

# ADK から vLLM のモデルを使う

最初の ADK の例では `model` に Gemini を指定していましたが、vLLM でセルフホストしたモデルを使うときは LiteLLM を利用します。
モデル名の `openai/` プレフィックスは LiteLLM に OpenAI 互換のプロバイダーを使うように指示するものです。リクエストを送る先の URL は `api_base` で決まります。
今回はローカルで認証なしのサーバーを起動したので、API キーにはダミー値を入れています。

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
        temperature=1,
        seed=115,
    ),
    instruction="Greet the user warmly in the message field.",
    output_schema=Greeting,
)
```

`LiteLlm()` に渡したキーワード引数は LiteLLM の `completion()` にそのまま渡されます。この記事ではここで `temperature` と `seed` を指定して結果を固定しました。

# ADK で実行したときの症状

このエージェントを `adk run` で実行し、「こんにちは！」と送りました。

<!-- TODO: 実行結果に置き換える。待ち時間、イベントの finish_reason（MAX_TOKENS）、途中で切れた JSON、検証エラーの有無 -->

```text
（ここに adk run の出力）
```

<!-- TODO: 秒数を記入 -->
返ってくるまでに約 ◯ 秒かかり、イベントの `finish_reason` は `MAX_TOKENS` でした。返ってきた JSON は `message` の閉じ引用符のあとで途切れていました。

`MAX_TOKENS` は、出力がトークン数の上限に達して打ち切られたことを示します。ADK で `max_tokens`（ADK の設定では `max_output_tokens`）を指定しないと、vLLM はコンテキスト長から入力の長さを引いた残りすべてを上限にします。この検証では `--max-model-len 2048` を指定したので上限は 2,000 トークンほどですが、本番のようにコンテキスト長が長いサーバーでは、上限に達するまでに何分もかかります。そのあいだ利用者には、レスポンスが返ってこないように見えます。

では、上限に達するまで、モデルは何を出していたのでしょうか。

# JSON を閉じられないのになぜ空白は出せるのか

レスポンスに期待しているのは、挨拶文 `message` と補足 `note` の 2つです。
上記のプログラムでは、ADK は LiteLLM 経由で strict な JSON Schema を送ります。そのため、Python では省略できる `note: str | None = None` も必須キーになります。

`note` がないときの完成形は以下のようになります

```json
{ "message": "こんにちは！", "note": null }
```

利用者の入力を「こんにちは！」に固定し、ADK が vLLM に送る `messages` と `response_format` を記録しました。その内容を vLLM に直接送り、温度 1、seed 115、`max_tokens` 1,024 で得られた出力がこちらです。末尾の空白は省いています。

```text
{
"message": "こんにちは！私はgreeting_agentです。今日はどのようなご用件でしょうか？😊"
```

モデルは挨拶を 23 トークンで書き、`message` の閉じ引用符まで出力しました。そのあとに続いたのは、改行とスペース 2 個の繰り返しです。改行のトークン 501 個と 2 スペースのトークン 500 個が交互に並び、残りの **1,001 トークン（空白 1,501 文字）** を使い切りました。`note` を書く前に、`finish_reason: "length"` で終了しています。
<!-- TODO: 秒数を記入 -->
この Mac では 1,024 トークンを出し切るまでに約 ◯ 秒かかりました。

## xgrammar が許すトークン

この位置で `}` を出すと、必須の `note` が欠けます。実際の出力トークン ID を先頭から xgrammar 0.2.8 に入れ直して、閉じ引用符の直後で次に選べるトークンを調べました。

| 次の候補           | xgrammar の判定 |
| ------------------ | --------------- |
| `}`、終了トークン  | 禁止            |
| `,`                | 許可            |
| 空白だけのトークン | 97 種を許可     |

カンマを選べば `note` に進めます。一方、JSON では値とカンマの間に空白を置けるので、改行を選んでも次の位置でまた改行を選べます。実際に続いた 1,001 トークンはすべて文法に沿っていました。

## モデルが選びたかったトークン

では、モデル自身は閉じ引用符の直後に何を出したかったのでしょうか。同じ位置から制約を外して、次のトークンの logprobs を取りました。

<!-- TODO: 実測値に置き換える -->

| 次のトークン | 確率 |
| ------------ | ---: |
| `}`          |    ◯ |
| 改行         |    ◯ |
| `,`          |    ◯ |

制約がなくても、greedy で選ばれるのは改行でした。モデルは `note` を書かずに、JSON を改行してから `}` で閉じようとしています。ところが、改行のあとで `}` を出そうとしても、xgrammar はそれを禁止します。禁止されたトークンを除くと、残った候補の中では空白が最も選ばれやすく、`,` はわずかな確率しか持ちません。そのため、空白を出して、また `}` を禁止されて空白を出す、という繰り返しになります。

温度 1 では各位置で `,` を引く確率がわずかにあります。その確率を p とすると、n トークンのあいだ一度も `,` を引かない確率は (1 − p)^n です。p が小さいと、上限までに抜け出せないことが起きます。

## モデルは `note` が必須だと知らない

モデルが `note` を書かずに閉じようとするのは、`note` が必須だと知らないからです。

今回使った vLLM 0.34.0 の汎用の Hugging Face レンダラーでは、API の `response_format` に渡したスキーマは xgrammar が参照します。一方、モデルが読むプロンプトには自動で追加されません。[`ChatParams` の `response_format`](https://github.com/vllm-project/vllm/blob/v0.34.0/vllm/renderers/params.py#L113-L115) は、API の情報を必要とするレンダラーのためのもので、[チャットテンプレートに渡す引数](https://github.com/vllm-project/vllm/blob/v0.34.0/vllm/renderers/params.py#L149-L154)には含まれません。

モデルに届くのは、ADK の指示文「Greet the user warmly in the message field.」と利用者の入力だけです。指示文が触れているのは `message` だけです。そのため、モデルは挨拶を書き終えた時点で JSON を閉じようとします。一方、xgrammar はスキーマを知っているので、`note` のない JSON を閉じさせません。モデルと xgrammar が別々の情報で動いているために、次の流れでループに入ります。

1. スキーマがプロンプトに入らないので、モデルは `note` が必須だと知らない。
2. モデルは `message` を書き終えると `}` で JSON を閉じようとするが、`note` が欠けるので xgrammar がそれを禁止する。
3. JSON の文法では空白なら許されるので、モデルは改行や空白を出し続け、トークンの上限に達する。

## どのくらいの頻度で起きるのか

同じリクエストを温度 1、seed 101〜120 の 20 回で送ると、既定の設定では 19 回が完了しました。この小さなスキーマで失敗したのは 20 回に 1 回で、ここで見せた seed 115 はその 1 回です。

件数だけを見ると、まれな失敗に見えます。この記事の論拠は件数ではなく、上で示したトークン単位の解析です。`}` が禁止され、空白が許される位置にモデルがいる限り、どのリクエストでも同じことが起こりえます。

<!-- TODO（任意）: 必須項目を増やしたスキーマで同じ 20 回を測り、結果を追記する -->

# スキーマをプロンプトにも書く

原因がモデルにスキーマが届かないことなら、スキーマをプロンプトにも書けば防げるはずです。vLLM の [Structured Outputs のドキュメント](https://docs.vllm.ai/en/v0.34.0/features/structured_outputs/)にも、スキーマと各項目の埋め方をプロンプトにも示すと結果の改善につながる場合がある、という Tip が載っています。

そこで、API に渡すスキーマを一行の JSON にして system メッセージの末尾にも追加し、全項目をプロパティ順に返すよう指示しました。同じ「こんにちは！」と seed 115 で、今度は 30 トークンで `note` まで含む JSON が完成しました。

<!-- TODO: 実際の出力に置き換える -->

```json
（ここに 30 トークンで書き終えた JSON）
```

## ADK で使う

ADK では、`before_model_callback` でモデルに送る前のリクエストに手を加えられます。`output_schema` のスキーマを指示文に書き足すコードは次のとおりです。

```python
import json

from google.adk import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models import LlmRequest, LlmResponse
from google.adk.models.lite_llm import LiteLlm
from google.genai import types
from pydantic import BaseModel

class Greeting(BaseModel):
    message: str
    note: str | None = None

def add_schema_to_instruction(
    callback_context: CallbackContext, llm_request: LlmRequest
) -> LlmResponse | None:
    schema = json.dumps(Greeting.model_json_schema(), ensure_ascii=False)
    llm_request.append_instructions([
        "Respond with a single JSON object that conforms to this JSON Schema. "
        'Output every property in the order listed under "properties", '
        "and nothing else:\n" + schema
    ])
    return None  # None を返すと、書き換えたリクエストでモデルを呼び出す

root_agent = Agent(
    name="greeting_agent",
    model=LiteLlm(
        model="openai/gemma-4-e4b",
        api_base="http://127.0.0.1:18297/v1",
        api_key="local-probe",
    ),
    instruction="Greet the user warmly in the message field.",
    output_schema=Greeting,
    before_model_callback=add_schema_to_instruction,
    # 万一ループしても、待ち時間がコンテキスト長に比例しないよう上限を置く
    generate_content_config=types.GenerateContentConfig(max_output_tokens=512),
)
```

ADK 経由でも同じ seed で呼び出すと、スキーマを書き足す前は `MAX_TOKENS`、書き足したあとは `STOP` がイベントに記録されました。

`max_output_tokens` は、空白のループそのものは防ぎません。ただ、上限を置いておけば、ループしたときの待ち時間がコンテキスト長に比例して延びることはなくなります。

## サーバー側で空白を制限する

プロンプトを変えずに、xgrammar が許す空白をサーバー側で制限する方法も試しました。起動コマンドの `--structured-outputs-config` に `disable_any_whitespace` を足して、サーバーを再起動します。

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

20 回の試行で 18、19、20 という差は偶然でも十分に出る範囲です。この表から言えるのは、スキーマを指示文に書いた 2 条件では 40 回すべてが完了した、ということです。

既定の設定でも、温度 0（greedy）では完了しました。スキーマを指示文に書き足すと、空白が続いた seed 115 も完了しました。

空白の制限だけを有効にした条件では、seed 108 と 115 が別の位置で上限に達しました。この 2 件は `message` の文字列を閉じる前に絵文字を出し続けています。`disable_any_whitespace` が制限するのは、JSON の構文上の空白だけです。文字列の中身は制限を受けないので、`}` を禁止された状態から逃げる先が、構文上の空白から文字列の中に移っただけでした。

文字列の中でのループを抑えるには、スキーマに `maxLength` を付けて文字列の長さを制限する方法があります。Pydantic では `Field(max_length=200)` のように書くと、スキーマに `maxLength` が入ります。ただし、どのくらいの長さで切るのが妥当かは項目ごとに違ううえ、上限で切られた文字列は途中で終わります。根本の対策はモデルにスキーマを知らせることです。

## 再現用のファイル

:::details 挨拶の例を curl で再現する

起動コマンドは「vLLM でモデルを起動する」の節のものを使いました。
以下を `request.json` に保存します。system メッセージの後半は、ADK 2.9.2 が加えたエージェント名です。`return_token_ids` は、出力を xgrammar で入れ直すために指定しました。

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

スキーマを指示文にも書く条件では、次のコードでリクエストを作り、curl のファイル名を `@request-with-schema.json` に替えます。

```python
import json
from pathlib import Path

body = json.loads(Path("request.json").read_text(encoding="utf-8"))
schema = body["response_format"]["json_schema"]["schema"]
body["messages"][0]["content"] += (
    "\n\nRespond with a single JSON object that conforms to this JSON Schema. Output every property in the order listed under \"properties\", and nothing else:\n"
    + json.dumps(schema, ensure_ascii=False)
)
Path("request-with-schema.json").write_text(
    json.dumps(body, ensure_ascii=False), encoding="utf-8"
)
```

:::

:::details 閉じ引用符の直後で xgrammar が許すトークンを数える

`response.json` の出力トークン ID を xgrammar に入れ直し、`message` の閉じ引用符の直後で許されるトークンを数えます。vllm-metal に同梱の Python には xgrammar と torch が入っているので、それで実行しました。

```python
import json
import re
import sys
from pathlib import Path

import torch
import xgrammar as xgr
from transformers import AutoConfig, AutoTokenizer

model_dir = Path(sys.argv[1]).expanduser()  # ~/gemma-4-e4b-it-8bit
request = json.loads(Path("request.json").read_text(encoding="utf-8"))
response = json.loads(Path("response.json").read_text(encoding="utf-8"))
schema = request["response_format"]["json_schema"]["schema"]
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
/opt/homebrew/opt/vllm-metal/libexec/bin/python3 count_allowed.py ~/gemma-4-e4b-it-8bit
```

:::

:::details 閉じ引用符の直後の logprobs を取る

制約を外すため、Completions API にチャットテンプレート適用済みのトークン ID を直接渡します。`response.json` の `prompt_token_ids` と、出力の閉じ引用符までのトークン ID をつなげて送ります。`k` は前のスクリプトで表示した値です。

```python
import json
import sys
import urllib.request
from pathlib import Path

k = int(sys.argv[1])
response = json.loads(Path("response.json").read_text(encoding="utf-8"))
prompt = response["prompt_token_ids"] + response["choices"][0]["token_ids"][:k]

body = {
    "model": "gemma-4-e4b",
    "prompt": prompt,
    "max_tokens": 1,
    "temperature": 0,
    "logprobs": 20,
}
req = urllib.request.Request(
    "http://127.0.0.1:18297/v1/completions",
    data=json.dumps(body).encode("utf-8"),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as res:
    result = json.load(res)

top = result["choices"][0]["logprobs"]["top_logprobs"][0]
for token, logprob in sorted(top.items(), key=lambda x: -x[1]):
    print(repr(token), f"{2.718281828 ** logprob:.4f}")
```

:::

:::details 20 シードで完了数を数える

`request.json` と `request-with-schema.json` を、seed 101〜120 で送ります。`finish_reason` が `stop` で、かつ出力がスキーマに適合したものを完了と数えます。空白の設定を変えるときは、サーバーを再起動してからもう一度実行します。

```python
import json
import urllib.request
from pathlib import Path

import jsonschema

URL = "http://127.0.0.1:18297/v1/chat/completions"

def run(path: str) -> None:
    base = json.loads(Path(path).read_text(encoding="utf-8"))
    schema = base["response_format"]["json_schema"]["schema"]
    ok = []
    for seed in range(101, 121):
        body = {**base, "seed": seed}
        body.pop("return_token_ids", None)
        req = urllib.request.Request(
            URL,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req) as res:
            choice = json.load(res)["choices"][0]
        done = False
        if choice["finish_reason"] == "stop":
            try:
                jsonschema.validate(json.loads(choice["message"]["content"]), schema)
                done = True
            except (json.JSONDecodeError, jsonschema.ValidationError):
                pass
        print(path, seed, choice["finish_reason"], "完了" if done else "未完了")
        ok.append(done)
    print(f"{path}: {sum(ok)}/{len(ok)}")

run("request.json")
run("request-with-schema.json")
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

後ろの 2 つの PR は特定のモデルについて `response_format` をプロンプトに反映するものです。汎用のレンダラーでは、今も利用者がスキーマを指示文に書く必要があります。

## まとめ

この挨拶エージェントで応答が返らなかったとき、モデルは挨拶文を書き終えていました。スキーマを知らないモデルが `}` で閉じようとし、xgrammar がそれを禁止したため、必須の `note` に進む手前で空白を選び続けていました。上限の 1,024 トークンに達してから、途中で切れた JSON が返ってきます。

対策はスキーマを指示文にも書くことです。ADK では `before_model_callback` で書き足せます。あわせて `max_output_tokens` を指定しておくと、ループしたときの待ち時間を抑えられます。サーバー側で空白を制限しても、文字列の中でのループは防げませんでした。

試したのは Gemma 4 E4B だけですが、スキーマがプロンプトに入らない限り、ほかのモデルでも同じことが起こりえます。応答が返らないときは、`finish_reason` と出力の末尾を一緒に見ると、どの項目で何が起きたかを切り分けられます。
