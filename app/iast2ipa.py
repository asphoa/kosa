# -*- coding: utf-8 -*-
"""IAST → IPA 校正表（凍結 symbol table），供 /ai-demo 的 Matcha-TTS 面板做「IAST 便利轉換」用。

這是 ~/Claude/tts-test/iast2ipa.py 的核心表格 + 純函數子集（僅 iast2ipa，不含
deva2ipa/symbol_inventory/CLI/單元測試），去掉了 aksharamukha 依賴，方便直接
隨 corpus-site 部署到服務器。規則本體/理據見原始腳本的模組 docstring；此檔
只搬函數，不改邏輯。
"""
import re
import unicodedata

TABLE = {
    'a': 'a', 'ā': 'aː', 'i': 'i', 'ī': 'iː', 'u': 'u', 'ū': 'uː',
    'ṛ': 'r̩', 'ṝ': 'r̩ː', 'ḷ': 'l̩', 'ḹ': 'l̩ː',
    'e': 'eː', 'o': 'oː', 'ai': 'ai', 'au': 'au',
    'k': 'k', 'kh': 'kʰ', 'g': 'ɡ', 'gh': 'ɡʰ', 'ṅ': 'ŋ',
    'c': 'c', 'ch': 'cʰ', 'j': 'ɟ', 'jh': 'ɟʰ', 'ñ': 'ɲ',
    'ṭ': 'ʈ', 'ṭh': 'ʈʰ', 'ḍ': 'ɖ', 'ḍh': 'ɖʰ', 'ṇ': 'ɳ',
    't': 't', 'th': 'tʰ', 'd': 'd', 'dh': 'dʰ', 'n': 'n',
    'p': 'p', 'ph': 'pʰ', 'b': 'b', 'bh': 'bʰ', 'm': 'm',
    'y': 'j', 'r': 'r', 'l': 'l', 'v': 'ʋ',
    'ś': 'ɕ', 'ṣ': 'ʂ', 's': 's', 'h': 'ɦ',
    'ḻ': 'ɭ', 'ḻh': 'ɭʰ',
}

NASAL_PLACE = {
    'k': 'ŋ', 'kh': 'ŋ', 'g': 'ŋ', 'gh': 'ŋ',
    'c': 'ɲ', 'ch': 'ɲ', 'j': 'ɲ', 'jh': 'ɲ',
    'ṭ': 'ɳ', 'ṭh': 'ɳ', 'ḍ': 'ɳ', 'ḍh': 'ɳ',
    't': 'n', 'th': 'n', 'd': 'n', 'dh': 'n',
    'p': 'm', 'ph': 'm', 'b': 'm', 'bh': 'm',
}
NASALIZE = '̃'

_ALL_TOKENS = sorted(list(TABLE) + ['ṃ', 'ḥ', 'm̐'], key=len, reverse=True)
_STRIP = re.compile(r"[।॥\d'’ʼऽ\-–—,.;:!?()\[\]\"“”|/]+")


def normalize_iast(text: str) -> str:
    t = unicodedata.normalize('NFC', text).lower()
    t = t.replace('ṁ', 'ṃ')
    t = _STRIP.sub(' ', t)
    return re.sub(r'\s+', ' ', t).strip()


def tokenize(word: str):
    toks, i = [], 0
    while i < len(word):
        for tok in _ALL_TOKENS:
            if word.startswith(tok, i):
                toks.append(tok); i += len(tok); break
        else:
            raise ValueError(f"未知 IAST 字符 {word[i]!r} (U+{ord(word[i]):04X}) in {word!r}")
    return toks


def word2ipa(word: str) -> str:
    toks = tokenize(word)
    out = []
    for idx, tok in enumerate(toks):
        nxt = toks[idx + 1] if idx + 1 < len(toks) else None
        if tok == 'ḥ':
            out.append('h')
        elif tok == 'm̐':
            out.append(NASALIZE)
        elif tok == 'ṃ':
            if nxt is None:
                out.append('m')
            elif nxt in NASAL_PLACE:
                out.append(NASAL_PLACE[nxt])
            else:
                out.append(NASALIZE)
        else:
            out.append(TABLE[tok])
    return ''.join(out)


def iast2ipa(text: str) -> str:
    return unicodedata.normalize(
        'NFD', ' '.join(word2ipa(w) for w in normalize_iast(text).split())
    )
