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
