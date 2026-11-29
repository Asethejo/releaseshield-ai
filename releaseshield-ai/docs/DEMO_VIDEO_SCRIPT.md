# Demo video script (target: 2 min 45 s)

## Before recording
1. Run `python scripts/check_flagsmith.py --probe` and confirm all checks pass.
2. Start the app with `streamlit run app.py`. Set `GEMINI_API_KEY` so the Ask the Agent tab shows Gemini.
3. Click **Reset demo data** in the sidebar.
4. Arrange two windows side by side: the Flagsmith dashboard on the left, ReleaseShield on the right.
5. Use a clean browser profile at 1920×1080.

## Storyboard

| Time | On screen | Narration |
|---|---|---|
| 0:00–0:20 | Overview tab | "AI features break in production. A bad release reaches thousands of users before anyone can switch it off. ReleaseShield is an AI release-safety agent that uses Flagsmith to roll out, monitor and recover, with a human approving every change." |
| 0:20–0:45 | Release Studio, Load demo, Run assessment | "The developer describes the release. The agent scores risk, explains each factor, and proposes a staged rollout. Medium risk means 10, 25, 50, then 100 percent." |
| 0:45–1:00 | Approvals tab, Approve | "Nothing has touched production yet. A human approves the launch. Watch the flag appear in Flagsmith." Switch to the Flagsmith dashboard. |
| 1:00–1:20 | Live Monitor, Simulate traffic, Request advance, Approve | "Flagsmith serves the rollout. The app buckets users by a stable hash, so 10 percent means the same users every time. The health gate has to pass before the next stage can be requested." |
| 1:20–1:45 | Inject failure, Simulate traffic | "Now we break the feature. The error rate climbs. The incident detective correlates the spike with the flag exposing those users." |
| 1:45–2:10 | Ask the agent to propose a rollback, Approve | "The agent proposes a rollback with the evidence. A human approves it. Flagsmith disables the flag and no redeploy is needed." Show the flag switch to off in Flagsmith. |
| 2:10–2:25 | Time to Mitigate tab | "Time to mitigate is measured from detection to the approved rollback, including human approval. Compared with a 30-minute manual baseline, that is the saving." |
| 2:25–2:45 | Audit & Evidence, download evidence pack | "Every decision and every Flagsmith call is in the audit trail, and the evidence pack exports for review. ReleaseShield uses Flagsmith for the rollout and the rollback, and keeps a human in the loop for both." |

## Recording tips
- Keep cuts between steps clean. Don't show loading spinners.
- Say the Flagsmith flag name aloud when it appears.
- State the limitations in one sentence: "Traffic is simulated in this demo; the same pipeline takes real events."
