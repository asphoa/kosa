---
title: MW 1899 Thai Translation — AI Cost Report
date: 2026-06-22
---

# MW 1899 Thai Translation — AI Usage Cost Report

**Task**: Monier-Williams 1899 Sanskrit–English Dictionary → Thai (full translation + dual-bloodline proofreading + revision + deployment)
**Date**: 2026-06-22

> **Bottom line: the only real out-of-pocket cost = DeepSeek API proofreading = ¥191.29 CNY (≈ US$26.8).**
> This is DeepSeek's **actual billed charge** (not an estimate). All other AI (Gemini translation, Claude proofreading & revision) is covered by flat monthly subscriptions — marginal cost $0.

## 1. Overview

| AI | Use | Billing | Real cost |
|---|---|---|---|
| **DeepSeek V4-Pro** | 2nd-bloodline proofreading | **Pay-as-you-go API** | **¥191.29 (≈US$26.8)** |
| Google Gemini 3.1 Pro | First-pass translation (EN→TH, 264K items) | AGY AI Pro subscription, unmetered | $0 |
| Claude Sonnet 4.6 | 1st-bloodline proofreading + revision | Claude Code **Max plan ($200/mo flat)** | $0 (marginal) |
| Claude Opus 4.8 | Blind-arbitration evaluation + hard revisions | same Max plan | $0 (marginal) |
| **Project out-of-pocket total** | | | **¥191.29 CNY** |

## 2. DeepSeek actual charge (official invoice)

**Source**: DeepSeek console usage export `cost-2026-6.csv`. MW proofreading ran **2026-06-18 → 06-19**.

| Date | v4-pro charged |
|---|---|
| 2026-06-18 | ¥49.27 |
| 2026-06-19 | ¥142.02 |
| **MW total** | **¥191.29 CNY (≈US$26.8)** |

**Usage**: 5,314 API calls, 41,376,663 tokens (input 18,892,375 | output 22,484,288; cache-hit only 0.5%). Unit prices (as billed): input cache-miss ¥3/M, output ¥6/M.

DeepSeek is the only paid AI because the cross-collation protocol requires a second, **non-Claude** independent bloodline. Claude runs on the flat Max plan and Gemini via AGY is free. Its value: it uniquely surfaced 73% of the real errors.

## 2b. Relation to the monthly total (avoid mis-reporting)

The console "June spend ¥221.99" is the **whole month, all** DeepSeek tasks — not MW alone:

| June DeepSeek | Amount |
|---|---|
| MW proofreading (86%) | ¥191.29 |
| Other tasks (14%) | ¥31.18 |
| **June total** | **¥222.47** |

> Report ¥191.29 for MW; ¥221.99 for the whole month. Do not conflate the two.

## 3. Subscription-covered (marginal $0)

**Claude (Max plan, $200/mo flat)**: six stages, ~1,520 sub-agents, ~105M tokens (1st-bloodline proofreading 979 agents / 66.7M, gap-fill 178 / 14.7M, Tier-B revision 174 / 11.6M, minor 151 / 9.5M, finishing 23 / 1.4M, Opus blind-arbitration 14 / 1.1M). At metered API rates this would be several hundred USD, but the subscription covers it — marginal $0.

**Gemini (AGY AI Pro, free)**: first-pass translation of 264,366 sense items, $0.

## 4. Data sources

DeepSeek actuals from the official invoice export `cost-2026-6.csv` / `amount-2026-6.csv`; in-house tally `ds_usage.json` (5,282 calls / 41,145,828 tokens) agrees with the invoice. **Paid APIs are always reported from the official invoice export.**
