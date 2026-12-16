"""curl が保存した応答を検証して、1 件 1 行の JSONL を出力する。"""
import json
import sys
from pathlib import Path

from jsonschema import validate, ValidationError

folder = Path(sys.argv[1])
for name, source in [('response','request.json'), ('fixed',folder/'with-schema.json')] + [
    (f'{c}-{i}', folder/f'{c}.json') for i in range(1,21) for c in 'ABC'
]:
    path = folder/f'{name}.json'
    if not path.exists():
        continue
    data = json.loads(path.read_text())
    schema = json.loads(Path(source).read_text())['response_format']['json_schema']['schema']
    choice = data['choices'][0]
    text = choice['message']['content']
    valid = False
    last = None
    try:
        validate(json.loads(text), schema)
        valid = True
    except (ValidationError, ValueError):
        try:
            last = list(json.loads(text.rstrip() + '}'))[-1]
        except (ValueError, IndexError):
            pass
    print(json.dumps(dict(id=name, finish=choice['finish_reason'],
        tokens=data['usage']['completion_tokens'], valid=valid,
        seconds=float((folder/f'{name}.time').read_text()),
        trailing=len(text)-len(text.rstrip()), last=last, text=text), ensure_ascii=False))
