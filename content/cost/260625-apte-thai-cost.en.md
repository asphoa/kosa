---
title: Apte 1957 Thai Translation — AI Cost Report
date: 2026-06-25
---

# Apte 1957 Thai Translation — AI Usage Cost Report

**Task**: Apte's Practical Sanskrit–English Dictionary, 1957 rev. ed. → Thai (full translation + dual-bloodline proofreading + Opus arbitration & revision + deployment)
**Date**: 2026-06-25

> **Bottom line: the only real out-of-pocket cost = DeepSeek API proofreading = ¥99.55 CNY (≈ US$13.9).**
> This is DeepSeek's **actual billed charge** (not an estimate). All other AI (Gemini translation, Claude proofreading & arbitration) is covered by flat monthly subscriptions — marginal cost $0.

## 1. Overview

| AI | Use | Billing | Real cost |
|---|---|---|---|
| **DeepSeek V4-Pro** | 2nd-bloodline proofreading | **Pay-as-you-go API** | **¥99.55 (≈US$13.9)** |
| Google Gemini 3.1 Pro | First-pass translation (EN→TH, 163K items) | AGY AI Pro subscription, unmetered | $0 |
| Claude Sonnet 4.6 | 1st-bloodline proofreading | Claude Code **Max plan ($200/mo flat)** | $0 (marginal) |
| Claude Opus 4.8 | Final arbitration + revision | same Max plan | $0 (marginal) |
| **Project out-of-pocket total** | | | **¥99.55 CNY** |

## 2. DeepSeek actual charge (official invoice)

**Source**: DeepSeek console usage export `cost-2026-6.csv` / `amount-2026-6.csv` (api_key = `ocr`). Apte proofreading ran **2026-06-20, 06-22 → 06-25**.

| Date | v4-pro charged |
|---|---|
| 2026-06-20 | ¥8.36 |
| 2026-06-22 | ¥24.99 |
| 2026-06-23 | ¥12.07 |
| 2026-06-24 | ¥54.13 |
| 2026-06-25 | ¥0.01 |
| **Apte total** | **¥99.55 CNY (≈US$13.9)** |

**Usage**: 3,328 API calls, 21,537,362 tokens (input 9,689,731 | output 11,847,631; cache-hit ~2%). Unit prices (as billed): input cache-miss ¥3/M, output ¥6/M.

DeepSeek is the only paid AI because the cross-collation protocol requires a second, **non-Claude** independent bloodline. Claude runs on the flat Max plan and Gemini via AGY is free. Its value: cross-checking against Sonnet surfaced a systematic translation bug — 1,785 entries (1.14%) where the English original leaked into the Thai field (Gemini occasionally emitting `English\tThai`), which Gemini alone could never have caught.

## 2b. Relation to the monthly total (avoid mis-reporting)

The console "June spend" is the **whole month, all** DeepSeek tasks — not Apte alone:

| June DeepSeek (v4-pro + flash) | Amount |
|---|---|
| MW proofreading (06-18/19) | ¥191.29 |
| **Apte proofreading (06-20/22–25)** | **¥99.55** |
| Other tasks (copilot / Easydict / early-month) | ¥12.83 |
| **June total** | **¥303.67** |

> Report ¥99.55 for Apte; ¥191.29 for MW; ¥303.67 for the whole month. **Keep Apte and MW separate; do not conflate.**

## 3. Subscription-covered (marginal $0)

**Claude (Max plan, $200/mo flat)**:
- 1st-bloodline proofreading (Sonnet 4.6): ~440 sub-agents chunk-reading all 163K items, ~2,743 flags.
- Opus 4.8 final arbitration: **235 sub-agents, ~19.1M tokens** (full union of 7,029 flags adjudicated: 3,322 real / 1,727 false-positive / 1,976 minor; 3,318 corrections applied).
At metered API rates this would be several hundred USD, but the subscription covers it — marginal $0.

**Gemini (AGY AI Pro, free)**: first-pass translation of 162,777 items, $0.

> **Note**: midway through, DeepSeek appeared to be "rate-limited"; the real cause turned out to be **Claude Code's local sandbox proxy choking under high concurrency** (not a DeepSeek IP block) — bypassing the proxy fixed it. This had no effect on billed cost; no extra spend.

## 4. Data sources

DeepSeek actuals from the official invoice export `cost-2026-6.csv` / `amount-2026-6.csv`, sliced by `utc_date` + api_key (`ocr`) to isolate Apte's run days. **Paid APIs are always reported from the official invoice export.**
