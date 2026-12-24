# vLLM の構造化出力の検証

記事の [curl による再現手順](./curl/README.md) と [実測データ](./curl/results.jsonl) は curl ディレクトリにあります。

## XGrammar で次に選べるトークンを数える

`verification` の uv ワークスペースで Python 3.12 を使います。記事の手順で Gemma 4 の設定とトークナイザーを `/tmp/gemma-4-e4b-it-8bit` に用意してください。モデルの重みや vLLM サーバーは不要です。

リポジトリのルートから実行します。

```bash
cd verification/vllm-structured-output-never-end
uv run count_allowed.py
```

記事と同じ `count_allowed.py` が、同じディレクトリの `request.json` と `failed.json` を読み込みます。`failed.json` は記事の応答から検証に必要な `choices[0].message.content` だけを収めた例です。手元の応答を使う場合は、`total_count` の数値のあとに空白が続いたレスポンスを `failed.json` として保存してください。

候補は数値の直後で 122 個、改行とスペース 2 個を加えた直後で 102 個です。どちらも空白だけの候補は 97 個です。

## ADK でスキーマをプロンプトに含める

[記事](../../articles/vllm-structured-output-never-end.md)の条件 C と同じく、`--structured-outputs-config` を指定せずに vLLM を起動します。モデル名は `gemma-4-e4b`、接続先は `http://127.0.0.1:18297/v1` です。

```bash
cd verification/vllm-structured-output-never-end/greeting-agent
uv run --locked check_greeting.py
```

[検証スクリプト](./greeting-agent/check_greeting.py) は、[instruction に直接書く例](./greeting-agent/schema_direct.py)と [before_model_callback で追加する例](./greeting-agent/schema_callback.py) に、それぞれ新しいセッションで「こんにちは！」と送ります。HTTP リクエストの本文と ADK の応答を表示し、次の点を確認します。

- システムプロンプトに `Greeting.model_json_schema()` の内容が含まれる。
- `response_format` が `json_schema` で、`strict: true` と `additionalProperties: false` が設定されている。
- 終了理由が `STOP` で、応答が送信したスキーマと `Greeting` の両方を満たし、キーが `message`、`note` の順に並ぶ。

vLLM 0.35.0、ADK 2.15.1、LiteLLM 1.109.5 で各 1 回試したところ、両方とも次の結果になりました（整形済み）。既存のサーバーと共存させるため、検証時はポートだけを 18298 に変更しました。

```json
{"message": "こんにちは！", "note": null}
```

空白制限を有効にした条件 B のサーバーでも両方とも検証を通りましたが、`message` の先頭に余分なカンマが付きました。挨拶の文面は自動判定の対象外です。

## ADK 経由の検証記録

記事「vllm-structured-output-never-end」のための検証用ディレクトリです。

## 目的

[蔵書検索の検証手順と実測結果（3 条件 × 20 回）](./library.md)

vLLM の構造化出力に関する挙動と、その再現条件を検証します。

エージェントへの指示は日本語です。英語の指示を使った検証と比較する際は、プロンプトが異なる点に注意してください。

## 再現手順

`127.0.0.1:18297` でモデル名 `gemma-4-e4b` の vLLM サーバーを起動し、次を実行します。認証を必要としないローカルサーバーでも、LiteLLM のクライアントには仮の API キーが必要です。

```bash
cd verification/vllm-structured-output-never-end/greeting-agent
uv sync
uv run adk run app 'Hello'
```

記事の英語の指示文で再現する場合は、同じディレクトリで次を実行し、「こんにちは！」と入力します。`reproduction/agent.py` は temperature 1、seed 115、出力上限 1,024 トークンを指定しています。

```bash
uv run adk run reproduction
```

ADK 2.15.1 と LiteLLM 1.109.5 では、約 61 秒後に `MAX_TOKENS` で終了し、`message` の後に空白が続く未完了の JSON が返りました。生成結果は環境やモデルの状態によって変わる可能性があります。

元の発生時と同様に seed、temperature、出力上限を指定しない場合は、`uv run adk run default_reproduction` を実行します。同じ環境で「こんにちは！」を 21 回試したところ、すべて `STOP` で終了し、今回の試行では症状を再現できませんでした。

## 必須項目を増やした場合の比較

英語の指示文と入力は同じまま、`Greeting` に文字列型の必須項目 `language`、`tone`、`intent`、`follow_up` を追加しました。seed、temperature、出力上限はどちらも指定していません。前述の 21 回とは別に、次のコマンドを各 5 回実行しました。

```bash
uv run adk run --jsonl default_reproduction 'こんにちは！'
uv run adk run --jsonl extended_reproduction 'こんにちは！'
```

| 項目数 | 各回の出力トークン数 | 全項目を含む JSON で STOP | 空白が続いて上限に到達 |
| --- | --- | --- | --- |
| 2 | 62、50、58、29、37 | 5/5 | 0/5 |
| 6 | 74、107、128、97、87 | 5/5 | 0/5 |

出力は長くなりましたが、この試行では発生頻度の差は判断できません。入れ子と配列を含む例は[蔵書検索の検証](./library.md)で扱っています。
