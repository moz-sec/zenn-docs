#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
out=${1:?保存先の新しいディレクトリ名を指定してください}
mkdir -p "$out"
url=http://127.0.0.1:18297/v1/chat/completions
add_schema() {
  jq '.messages[0].content += ("\n\nRespond with a single JSON object that conforms to this JSON Schema. Output every property in the order listed under \"properties\", and nothing else:\n" + (.response_format.json_schema.schema | tojson))' "$1"
}
post() {
  if [[ -s "$out/$2.json" && -s "$out/$2.time" ]] && jq -e '.choices[0].finish_reason' "$out/$2.json" >/dev/null; then
    return
  fi
  curl -fsS "$url" -H 'Content-Type: application/json' --data-binary "@$1" \
    -o "$out/$2.json" -w '%{time_total}\n' > "$out/$2.time"
  jq -r --arg id "$2" '[$id, .choices[0].finish_reason, .usage.completion_tokens, (.choices[0].message.content | length)] | @tsv' "$out/$2.json"
}
add_schema request.json > "$out/with-schema.json"
add_schema library.json > "$out/B.json"
jq '.response_format.json_schema.schema |= (del(.properties.note) | .required -= ["note"])' library.json > "$out/C.json"
cp library.json "$out/A.json"
post request.json response
post "$out/with-schema.json" fixed
for ((i=1; i<=20; i++)); do
  case $((i % 3)) in
    1) order="A B C" ;;
    2) order="B C A" ;;
    0) order="C A B" ;;
  esac
  for condition in $order; do
    post "$out/$condition.json" "$condition-$i"
  done
done
