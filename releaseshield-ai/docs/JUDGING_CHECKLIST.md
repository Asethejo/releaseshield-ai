# Judging checklist: ReleaseShield AI (Track 02)

Evidence column says where a judge can see each point in the running product or the video.

## Track 02 requirements

| Requirement | How ReleaseShield meets it | Evidence |
|---|---|---|
| Flagsmith CLI, API or MCP server | Flagsmith CLI (`flagsmith feature create`, `flagsmith flag enable/disable`, `flagsmith flag update --value`) for every flag change, selected with `FLAGSMITH_BACKEND=cli`. The Management API is the fallback backend, and the Edge API serves reads | `core/flagsmith_cli.py`; the audit trail records each CLI command |
| Saves real time | Time to mitigate is measured from incident detection to the approved rollback, compared with an editable manual baseline | Time to Mitigate tab |
| A human approves changes | Every launch, advance and rollback waits for an approval. Rejected changes never reach Flagsmith | Approvals tab; decision history |
| Clear output | Risk score with factors, AI brief, audit trail, Markdown evidence pack | Release Studio; Audit & Evidence tab |

## Judging criteria

### 1. Use of Flagsmith
Flagsmith is in the critical path:
- Launch creates the feature, sets the rollout percentage and enables it.
- The protected Job Portal reads flag state on every request to decide who gets the AI scorer.
- Rollback is a flag change, so the feature is disabled with no redeploy.
- The Flagsmith dashboard can be shown alongside the app during the demo.

Proof to show: run `python scripts/check_flagsmith.py --probe` before recording, then keep the Flagsmith environment open on screen.

### 2. Impact
- Problem: a bad AI feature reaches thousands of users before anyone can switch it off.
- Users: release managers, SRE and engineering teams doing progressive delivery.
- Measured result: average time to mitigate, against an editable manual baseline.

### 3. Creativity
Most AI-plus-flags projects generate flags from a prompt. ReleaseShield combines four steps that are rarely built together: explainable risk scoring, health-gated staged rollouts, incident correlation to a specific flag, and approval-gated rollback. Gemini uses function calling but can only propose actions.

### 4. Demo video
Follow `docs/DEMO_VIDEO_SCRIPT.md`. It covers the problem, what was built, and how Flagsmith fits in, in under three minutes.

## Honest limitations (say these in the video)
- Traffic is simulated. In production the application would stream real request events into the same metrics table.
- Flagsmith controls flags. It does not detect errors. The monitoring layer does that.
- The manual baseline of 30 minutes is an assumption, and the README says how to replace it with a measured value.
- Percentage rollouts use hash bucketing in the application, so they work on Flagsmith's free tier.
