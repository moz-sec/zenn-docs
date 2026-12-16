# 蔵書検索での空白ループの検証

夏目漱石の蔵書3冊と「夏目漱石の本で、今借りられるものはありますか？」という質問を毎回、新しい ADK セッションに渡す。指示文は「あなたは図書館の蔵書検索アシスタントです。蔵書データをもとに、利用者の質問に答えてください。」とした。

| 条件 | 出力スキーマ | 指示文への追記 |
| --- | --- | --- |
| A | S1（最後に `note` あり） | なし |
| B | S1 | strict 変換後のスキーマと全項目を順番に返す指示 |
| C | S3（`note` なし） | なし |

C は今回の比較用の名称で、サーバー側の空白制限は全条件で変更していない。S3 でも `query_type`、`items`、`total_count`、`summary` は必須。S1 は S3 に `note: str | None = None` を追加したもので、ADK の変換後は `note` キーも必須になる。貸出状況の3値は Literal で定義した。

## 実行

vLLM 0.35.0、Google ADK 2.15.1、LiteLLM 1.109.5 を使用。Apple Silicon 上の MLX 版 Gemma 4 E4B（8 bit）で実行した。

```bash
VLLM_METAL_BACKEND=mlx vllm serve /tmp/gemma-4-e4b-it-8bit --served-model-name gemma-4-e4b --host 127.0.0.1 --port 18297 --language-model-only --max-model-len 2048
```

別のターミナルでリポジトリのルートから実行する。

```bash
cd verification/vllm-structured-output-never-end/greeting-agent
uv run python library_check.py ../library-new.jsonl --rounds 20
```

各周の実行順を ABC、BCA、CAB とずらし、1件ずつ送る。seed、temperature、出力上限はクライアントで指定しない。条件 B は ADK の非公開関数 `_to_litellm_response_format` を使い、変換結果を指示文にも追加する。ツールは使わない。

[実測データ](./library-results.jsonl) の `elapsed` は ADK の実行開始から終了理由のあるイベントを受け取るまでの秒数。`tokens` は出力トークン数、`trailing` は末尾の空白文字数。`parsed` は JSON として読めるか、`valid` は strict スキーマに適合するかを示す。回答内容の正誤は採点していない。

## 結果

| 条件 | 完了 | `summary` の後で空白が続いた | `total_count` の後で空白が続いた |
| --- | ---: | ---: | ---: |
| A（`note` あり） | 5/20 | 9 | 6 |
| B（`note` あり、スキーマと出力順を指示） | 20/20 | 0 | 0 |
| C（`note` なし） | 14/20 | 0 | 6 |

未完了の 21 件はすべて MAX_TOKENS で、1,911 トークンを生成した。末尾の空白は 2,607〜2,752 文字。空白を取り除いて閉じ括弧を補い、最後のキーを調べた。完了した回の所要時間の中央値は A が 9.04 秒、B が 6.50 秒、C が 7.28 秒。未完了の回は A が 120.34 秒、C が 124.91 秒だった。

C でも summary が必須のため、note の有無だけでは全件の失敗を説明できない。B はスキーマと出力順を同時に指示しており、個別の効果は未測定。

初回の並列試行は接続エラーで結果がなく、再起動後の逐次実行だけを集計した。計測後、終了イベントで読み取りを中断せず最後まで消費するように変更し、B で動作を確認した。この確認分は集計に含めていない。
