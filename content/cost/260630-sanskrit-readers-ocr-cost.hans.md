---
title: 梵语读本 OCR 项目 — AI 成本报告
date: 2026-06-30
---

# 梵语读本 OCR 项目 — AI 使用成本报告

**任务**：St James School 梵语分级读本 7 本、1278 页扫描件 → 双视觉源 OCR + 异源互校 + Opus 逐图终判
**日期**：2026-06-30

> **结论：本项目真实自付支出 = US$0。**
> 全程由免费算力额度与固定月费订阅覆盖，绑定银行卡未产生任何扣费。

## 一、总览

| AI | 用途 | 计费方式 | 真实支出 |
|---|---|---|---|
| Google Gemini 3.5 Flash | 主源 OCR（1278 页，页拆上下半防截断） | AGY（Antigravity）AI Pro 订阅，零计费 | $0 |
| dots.mocr（Modal L4 · vLLM） | 第二源 OCR（1278 页） | Modal Starter 计划 $30/月免费 credits | $0（耗 ~$5 credits，卡未扣） |
| Claude Opus 4.8 | 188 个分歧页逐图终判（看原图裁两源） | Claude Code Max 订阅（固定月费） | $0（边际） |
| **项目自付合计** | | | **US$0** |

## 二、各项说明

- **dots / Modal**：官方 vLLM 镜像跑 `rednote-hilab/dots.mocr` 于 L4，每页 ~13 秒，全本约 $4-5 算力——
  全额由 Modal Starter 计划每月 $30 免费 credits 抵扣。账单 **Total Spend = $0.00**，绑定卡无任何扣费。
  （Kaggle 免费 T4 对 dots 视觉塔判死，故第二源改走 Modal vLLM。）
- **Gemini / AGY**：经 Antigravity CLI 的 Google AI Pro 订阅，Gemini 配额零计费；撞周/5 小时配额时自动等待刷新，
  不转付费 API。
- **Opus 终判**：约 1300 万 token（pilot + 全量 + 补跑），走 Claude Code Max 20× 订阅，边际成本 $0。
- **未动用**：DeepSeek（本项目跳过按量文本层校对，改免费确定性 QC）、任何 Vertex / 付费 API / 绑卡 GCP。

## 三、成果

双源各 1278 页 → 异源比对（1090 页两源一致直接定稿，188 页分歧）→ Opus 逐图终判
（dots 胜 91 / Gemini 胜 55 / 合并 37）→ 成品 1278 页 best-of-both。**第二源在 91 个分歧页上纠正了主源的截断与幻觉**，
异源互校的价値以零自付实现。
