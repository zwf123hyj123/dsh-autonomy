# ime · 输入法（本地）

| 文件 | 是什么 |
|---|---|
| `pinyin_ime_final.py` | 解码器：带声调拼音 → 汉字（beam + 字符 LM + 磁带上下文） |
| `错误本.json` | 拼音串 → 正确句子（精确查表；格式见 `错误本.示例.json`） |

**不随仓库发布的数据**（都能从语料重建）：
- `pinyin_ime_cache.pkl`（字频/二元表）
- `pinyin_tone_data5.pkl`（带声调字/词库）
- `char_lm_transformer_big3.pt`（字符 LM 权重，格式见 `model/权重说明.md`）

示例：`{"ni3 hao3": "你好"}` —— 键是 `lazy_pinyin(text, style=TONE3)` 用空格连起来的拼音串。
`错误本.示例.json` 给出格式；真正用的时候放你自己的 `错误本.json`。
