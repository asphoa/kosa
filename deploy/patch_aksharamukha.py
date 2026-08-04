#!/usr/bin/env python3
"""aksharamukha 2.3（PyPI 最新版）在 Python 3.12+ 上匯入會直接失敗：
PreProcess.py 開頭 `from ast import Str`，ast.Str 已在 3.12 移除。
這行 import 全檔案沒有任何地方真的用到，是廢棄殘留，砍掉即可，不影響任何功能。

套件本身沒有再更新去修這個坑，每次在新環境 `pip install aksharamukha` 之後
都要重跑這支腳本一次，否則本機轉寫服務（app/views_translit.py）會直接匯入失敗。

用法：
  ./.venv/bin/python3 deploy/patch_aksharamukha.py
"""
import importlib.util
import sys

spec = importlib.util.find_spec("aksharamukha")
if spec is None or not spec.submodule_search_locations:
    print("找不到 aksharamukha 套件位置，確認是不是先 pip install aksharamukha 了？")
    sys.exit(1)

path = list(spec.submodule_search_locations)[0] + "/PreProcess.py"
BROKEN = "from ast import Str"

with open(path, encoding="utf-8") as f:
    text = f.read()

if BROKEN not in text:
    print(f"{path} 裡沒找到 `{BROKEN}`——可能已經補過了，或套件版本變了，人工確認一下。")
    sys.exit(0)

patched = text.replace(
    BROKEN,
    "# from ast import Str  # 260803 補丁：ast.Str 在 Python 3.12+ 已移除，"
    "這行全檔案沒用到、廢棄殘留，見 app/views_translit.py 開頭說明",
    1,
)
with open(path, "w", encoding="utf-8") as f:
    f.write(patched)
print(f"已補丁：{path}")
