---
title: "Sanskrit Readers OCR — AI Cost Report"
date: 2026-06-30
---

# Sanskrit Readers OCR — AI Cost Report

**Task**: 7 St James School Sanskrit graded readers, 1278 scanned pages → dual visual-source OCR + cross-collation + per-image Opus adjudication
**Date**: 2026-06-30

> **Bottom line: real out-of-pocket spend = US$0.**
> Everything was covered by free compute credits and flat monthly subscriptions; the linked card was never charged.

## 1. Overview

| AI | Role | Billing | Real spend |
|---|---|---|---|
| Google Gemini 3.5 Flash | Primary OCR source (1278 pp., top/bottom split to prevent truncation) | AGY (Antigravity) AI Pro subscription, zero-billed | $0 |
| dots.mocr (Modal L4 · vLLM) | Second OCR source (1278 pp.) | Modal Starter plan, $30/mo free credits | $0 (~$5 credits used, card untouched) |
| Claude Opus 4.8 | Per-image adjudication of 188 divergent pages | Claude Code Max subscription (flat monthly) | $0 (marginal) |
| **Project out-of-pocket total** | | | **US$0** |

## 2. Notes

- **dots / Modal**: the official vLLM image running `rednote-hilab/dots.mocr` on an L4, ~13 s/page, ~$4–5 of compute for the whole set — fully absorbed by Modal Starter's $30/mo free credits. Billing **Total Spend = $0.00**; no charge to the linked card. (Kaggle's free T4 was dead for dots' vision tower, so the second source went to Modal vLLM.)
- **Gemini / AGY**: via Antigravity CLI's Google AI Pro subscription; Gemini quota is zero-billed and auto-waits on weekly / 5-hour limits rather than spilling to a paid API.
- **Opus adjudication**: ~13 M tokens (pilot + full run + retry), on the Claude Code Max 20× subscription — marginal cost $0.
- **Not used**: DeepSeek (the metered text-layer pass was skipped in favour of a free deterministic QC), and any Vertex / paid API / card-linked GCP.

## 3. Outcome

Two sources × 1278 pages → cross-collation (1090 pages where both agree, finalized directly; 188 divergent) → per-image Opus adjudication (dots won 91 / Gemini 55 / merged 37) → 1278 best-of-both final pages. **On 91 of the divergent pages the second source corrected the primary's truncations and hallucinations** — the value of cross-collation, delivered at zero out-of-pocket cost.
