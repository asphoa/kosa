---
title: 梵語讀本 OCR 項目 — AI 成本報告
date: 2026-06-30
---

# 梵語讀本 OCR 項目 — AI 使用成本報告

**任務**：St James School 梵語分級讀本 7 本、1278 頁掃描件 → 雙視覺源 OCR + 異源互校 + Opus 逐圖終判
**日期**：2026-06-30

> **結論：本項目眞實自付支出 = US$0。**
> 全程由免費算力額度與固定月費訂閱覆蓋，綁定銀行卡未產生任何扣費。

## 一、總覽

| AI | 用途 | 計費方式 | 眞實支出 |
|---|---|---|---|
| Google Gemini 3.5 Flash | 主源 OCR（1278 頁，頁拆上下半防截斷） | AGY（Antigravity）AI Pro 訂閱，零計費 | $0 |
| dots.mocr（Modal L4 · vLLM） | 第二源 OCR（1278 頁） | Modal Starter 計劃 $30/月免費 credits | $0（耗 ~$5 credits，卡未扣） |
| Claude Opus 4.8 | 188 個分歧頁逐圖終判（看原圖裁兩源） | Claude Code Max 訂閱（固定月費） | $0（邊際） |
| **項目自付合計** | | | **US$0** |

## 二、各項說明

- **dots / Modal**：官方 vLLM 鏡像跑 `rednote-hilab/dots.mocr` 於 L4，每頁 ~13 秒，全本約 $4-5 算力——
  全額由 Modal Starter 計劃每月 $30 免費 credits 抵扣。賬單 **Total Spend = $0.00**，綁定卡無任何扣費。
  （Kaggle 免費 T4 對 dots 視覺塔判死，故第二源改走 Modal vLLM。）
- **Gemini / AGY**：經 Antigravity CLI 的 Google AI Pro 訂閱，Gemini 配額零計費；撞週/5 小時配額時自動等待刷新，
  不轉付費 API。
- **Opus 終判**：約 1300 萬 token（pilot + 全量 + 補跑），走 Claude Code Max 20× 訂閱，邊際成本 $0。
- **未動用**：DeepSeek（本項目跳過按量文本層校對，改免費確定性 QC）、任何 Vertex / 付費 API / 綁卡 GCP。

## 三、成果

雙源各 1278 頁 → 異源比對（1090 頁兩源一致直接定稿，188 頁分歧）→ Opus 逐圖終判
（dots 勝 91 / Gemini 勝 55 / 合併 37）→ 成品 1278 頁 best-of-both。**第二源在 91 個分歧頁上糾正了主源的截斷與幻覺**，
異源互校的價値以零自付實現。
