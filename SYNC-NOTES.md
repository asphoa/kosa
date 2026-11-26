# Synchronization boundary — 2026-10-14

Shared source is saved to the private Forgejo remote. The original origin is unchanged.
Mac and BKK use the same shared commit; host-local files are ignored, never overwritten by Git synchronization.
Before this review, all dirty files, including untracked data, were archived and verified under ~/.local/state/forgejo-work-sync/backups/dirty-reviewed-20261014/kosa-site/ on each host.
Generated data, logs, credentials and environments are not covered by Git. Do not delete them merely because Git ignores them.
These commits preserve existing work; they do not certify every archived pipeline or authorize paid API calls, scheduled jobs or production deployment.

.claude/launch.json is Mac-local and untracked. requirements-bkk.txt is explicitly for BKK; normal requirements.txt is unchanged. app/cost_data.local.json preserves each host's current billing values and is ignored. deploy/*.env* is private and ignored. Existing host-specific AGENTS.md remains local. Production services, databases and deployment scripts were not invoked.

The deployment transfer excludes app/cost_data.local.json and deploy/kosa.env* independently of Git ignore rules. Copy a needed local configuration explicitly from a verified backup when setting up a new machine; Git pull intentionally does not supply it. These per-host archives are recovery copies, not an independent off-site backup.
