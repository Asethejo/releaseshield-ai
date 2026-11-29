# 🛡️ ReleaseShield AI

**An AI release-safety agent that uses Flagsmith to roll out features safely, detect incidents, and recover, with a human approving every change.**

Track 02: AI Agents and Feature Flags.

> Most AI-plus-flags projects create flags from chat. ReleaseShield answers a harder question: *should this release go out, how fast, and what do we do when it breaks?*

---

## What it does

| Stage | What happens | Who decides |
|---|---|---|
| **Assess** | Explainable risk score (0–100) from size, test signal, external dependencies, payments, migrations, and AI behaviour. Plus an AI-written release brief. | Agent |
| **Plan** | Risk level sets the rollout: Low `25→100`, Medium `10→25→50→100`, High `5→10→25→50→100`, Critical `1→5→10→25→50→100`. | Agent |
| **Approve launch** | Flag is created in Flagsmith, rollout % is set, flag is enabled. | **Human** |
| **Monitor** | Live error rate and p95 latency, attributed to the flag that exposed each user. | Automatic |
| **Gate advances** | The next stage is blocked while the health gate fails. A passing gate queues an advance. | Agent proposes, **human** approves |
| **Detect incidents** | The incident detective finds the flag most correlated with the error spike. | Agent |
| **Roll back** | Agent proposes disabling the suspect flag. Nothing changes until a human approves. | Agent proposes, **human** approves |
| **Evidence** | Every assessment, approval, and Flagsmith API call is in an audit trail. Download a Markdown evidence pack per release. | Automatic |

### Why Flagsmith is doing real work
- Flags are **created, enabled, and rolled out** through the Flagsmith Management API.
- The protected application **reads flag state from Flagsmith** on every request and uses it to decide who gets the AI scorer.
- Rollback is **a flag change in Flagsmith**: the feature is turned off without a deploy.
- Gradual rollouts use **stable hash bucketing**, so a 25% rollout means the same 25% of users every time.
- The Management API key stays server-side. The browser never sees it.

### Safety design
- The agent has **no write access** to Flagsmith. It produces findings and proposals. Only an approved decision triggers a Flagsmith call.
- A stage cannot be requested while the **health gate** is failing.
- Rejected launches never touch Flagsmith.
- Failed Flagsmith calls leave the approval **pending**, so it can be retried. The failure is recorded in the audit trail.

---

## Quick start (no accounts needed)

Requires Python 3.10 or newer.

```bash
cd releaseshield-ai
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Open http://localhost:8501.

With no Flagsmith keys set, the app runs in **Simulated Flagsmith** mode. It uses the same workflow, the same API call semantics, and the same audit trail, with the flag store kept locally in SQLite.

### Run the tests
```bash
pytest -q
```

---

## Going live with real Flagsmith

1. **Create a Flagsmith project** (free tier works) at https://app.flagsmith.com. Note the **Project ID** from the URL or project settings.
2. **Get the environment key.** Open your environment (for example, *Development*) → *Settings* → *Keys*. Copy the **client-side environment key**.
3. **Create a Management token.** Go to *Account settings* → *Personal access tokens* and create a token for the Management API.
4. Copy `.env.example` to `.env` and fill in:
   ```ini
   FLAGSMITH_MANAGEMENT_KEY=your-token
   FLAGSMITH_PROJECT_ID=12345
   FLAGSMITH_ENVIRONMENT_KEY=your-client-env-key
   ```
5. Optional: add `GEMINI_API_KEY` for LLM-written release briefs. The free tier of Google AI Studio is enough.
6. Run the connectivity check before the demo: `python scripts/check_flagsmith.py --probe`.
7. Restart the app. The sidebar badge changes to **Flagsmith: Live**.

Launching a release now creates a real feature in your Flagsmith environment. You can watch it appear in the Flagsmith dashboard.

> **Note on the API:** the live backend uses the public Flagsmith Management API (`/api/v1/projects/{id}/features/`, `/api/v1/environments/{key}/featurestates/`, `/api/v1/featurestates/{id}/`) and the Edge API (`/api/v1/flags/`). If your account returns a validation error on a write, check the request body against the current API reference at https://docs.flagsmith.com/api-ref. The request and response handling is isolated in `core/flagsmith_provider.py`, so any fix stays in one file.

---

## Demo script (for the judges' video)

1. **The problem (20 s).** "A feature that calls an AI model goes to 10,000 users. Errors spike. Someone has to find the cause and turn it off, fast."
2. **Release Studio (40 s).** Click *Load demo*, then *Run AI safety assessment*. Point to the risk score, the factors, the safeguards, and the staged plan.
3. **Human approval (20 s).** Open *Approvals*. Show that nothing has changed in Flagsmith yet. Approve. Show the flag appear.
4. **Gradual rollout (30 s).** In *Live Monitor*, simulate traffic. Show the rollout at 10%. Request the advance to 25%. Approve it.
5. **Incident (50 s).** Click *Inject failure* on `ai-resume-scoring`. Simulate traffic. The error spike appears. The incident detective names the flag. Click *Ask agent to propose a rollback*.
6. **Recovery (30 s).** Approve the rollback. Show the flag disabled and the error rate returning to baseline. Open the *Job Portal* tab to show that candidates now get the fallback experience.
7. **Evidence (20 s).** Open *Audit & Evidence*. Download the evidence pack. Show the exact Flagsmith calls that were made.

---

## Judging and submission materials

- `docs/JUDGING_CHECKLIST.md`: how each Track 02 requirement and judging criterion is met, with evidence.
- `docs/DEMO_VIDEO_SCRIPT.md`: a timed storyboard for the 3-minute video.
- `docs/PUBLISH.md`: GitHub and Streamlit Community Cloud steps.
- `docs/SUBMISSION_TEXT.md`: Devpost text draft.

## Project structure

```
releaseshield-ai/
├── app.py                      # Streamlit dashboard (UI)
├── core/
│   ├── config.py               # Settings from environment
│   ├── store.py                # SQLite: releases, approvals, audit, metrics
│   ├── risk.py                 # Explainable risk scoring and rollout bands
│   ├── flagsmith_provider.py   # Simulated and live Flagsmith backends
│   ├── agent.py                # AI briefs (Gemini or template) and incident detective
│   ├── workflow.py             # Propose → approve → execute → audit lifecycle
│   ├── monitor.py              # Traffic simulator with per-flag error attribution
│   └── demo_app.py             # The protected job portal and stable user bucketing
├── core/gemini_agent.py        # Gemini function calling over Python tools
├── scripts/check_flagsmith.py  # Pre-demo live Flagsmith check
├── docs/                       # Judging, demo script, publishing, submission text
├── tests/test_core.py
├── .streamlit/config.toml
├── requirements.txt
└── .env.example
```

## Deploy (free)

Streamlit Community Cloud: push to GitHub, then *New app* → select `app.py`. Under *Advanced settings → Secrets*, add the same keys as in `.env`. Use `FLAGSMITH_*` and `GEMINI_API_KEY`. SQLite data is ephemeral on that platform, which is fine for a demo.

## Limitations, stated honestly

- Traffic is **simulated**. In production, the application would stream real request events into the metrics table. Detection and gating logic stay the same.
- Flagsmith controls the flags. It does not detect application errors. The monitoring layer does that, and this project shows how the two fit together.
- Percentage rollouts are implemented as hash bucketing in the application, so they work on the free tier without Flagsmith's paid segment features.

## Using the Flagsmith CLI (Track 02)

Flag changes can run through the official Flagsmith CLI instead of direct API calls.

1. Install the CLI (v2 or later):
   - macOS/Linux: `curl -fsSL https://get.flagsmith.com | sh` or `brew install Flagsmith/tap/flagsmith`
   - Windows (PowerShell): `irm https://raw.githubusercontent.com/Flagsmith/flagsmith-cli/main/install.ps1 | iex`
2. In the project folder, run `flagsmith init` once. Log in, pick your project and environment. This writes `flagsmith.json`.
3. In `.env`, set `FLAGSMITH_BACKEND=cli`.
4. Check it: `python scripts/check_flagsmith.py --cli --probe`.

Flag changes then run commands such as `flagsmith flag enable ai-resume-scoring` and `flagsmith flag update ai-resume-scoring --value 25`. The audit trail records each command, so judges can see the CLI in use.

Flag changes need Flagsmith 2.263.0 or newer. Reads still come from the Edge API, which is what the protected app uses at runtime.
