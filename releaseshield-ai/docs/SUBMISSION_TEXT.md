# Devpost submission text (draft)

**Project name:** ReleaseShield AI

**Track:** 02, AI Agents and Feature Flags

**Tagline:** An AI release-safety agent that rolls features out through Flagsmith, detects incidents, and never changes production without a human.

**What it does:**
Developers describe a release. ReleaseShield scores its risk, explains each factor, and proposes a staged rollout. A human approves the launch in Flagsmith. Each rollout stage is health-gated and needs its own approval. When errors spike, the incident detective correlates the spike with the flag exposing those users, and the agent proposes a rollback. A human approves it, and Flagsmith disables the flag without a redeploy.

**How Flagsmith is used:**
- Flagsmith CLI (v2): creates the feature, sets rollout percentages and enables or disables flags. Every change is a real CLI command recorded in the audit trail. The Management API is a fallback backend.
- Edge API: the protected application reads flag state on every request.
- Stable hash bucketing decides who gets each experience, so rollouts are repeatable.

**How AI is used:**
- Gemini with function calling answers questions over live data through Python tools, and can propose rollbacks. It cannot change Flagsmith.
- Risk scoring and the incident detective are deterministic and explainable.

**Saves real time:** time to mitigate is measured from detection to the approved rollback, against an editable manual baseline.

**Human approval:** every launch, advance and rollback is approved by a person. Rejections are recorded and never reach Flagsmith.

**Built with:** Python, Streamlit, Flagsmith Management and Edge APIs, Google Gemini API, SQLite, pytest.

**Known limitations:** traffic is simulated in this demo. The manual baseline is an assumption. Percentage rollouts use application-side bucketing.

**Repository:** <github link>
**Live app:** <streamlit link>
**Demo video:** <video link>
