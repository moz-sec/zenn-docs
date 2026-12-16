# curl で確認する構造化出力

記事の起動コマンドで Gemma 4 E4B を 127.0.0.1:18297 に用意し、このディレクトリで実行する。送信には Bash、curl、jq を使う。集計にだけ Python と jsonschema が必要。

```bash
bash run.sh new-run
python3 summarize.py new-run > new-results.jsonl
```

同じ保存先を指定すると取得済みの応答を飛ばす。条件を変更する場合は別の保存先を使う。

- 挨拶は request.json と、スキーマと出力順を追記した with-schema.json を各 1 回送信する。
- 蔵書検索は A（library.json）、B（A の指示文にスキーマと出力順を追記）、C（A から note を削除）を各 20 回送信する。seed、temperature、出力上限は指定しない。
- results.jsonl の先頭 2 行は挨拶、続く行は蔵書検索。finish が stop かつ valid が true の応答を完了とする。回答内容の正誤は評価しない。
- seconds は curl の time_total、trailing は末尾の空白文字数。未完了の JSON は末尾の空白を除いて閉じ括弧を 1 個補い、読めた場合に最後のキーを last に記録する。

計測中に Metal のメモリ不足と実行環境の切断があり、41 件目と 52 件目の後にサーバーを再起動した。2 度目は一時ディレクトリのモデルを同名のリポジトリから再取得した。リビジョンは固定していない。応答を取得できなかった送信は再試行し、集計には含めない。
