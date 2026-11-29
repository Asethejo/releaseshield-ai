# Publishing: GitHub and Streamlit Community Cloud

## 1. Create the GitHub repository
```bash
cd releaseshield-ai
git init
git add .
git commit -m "ReleaseShield AI: Flagsmith-powered release safety agent"
git branch -M main
git remote add origin https://github.com/<your-username>/releaseshield-ai.git
git push -u origin main
```
Create the empty repository `releaseshield-ai` on github.com first. Keep it public so judges can open it. `.env` and `data/` are already in `.gitignore`, so your keys are not pushed.

## 2. Deploy to Streamlit Community Cloud
1. Go to https://share.streamlit.io and sign in with GitHub.
2. Click **Create app**, choose the repository, branch `main`, and main file `app.py`.
3. Open **Advanced settings → Secrets** and paste:
   ```toml
   FLAGSMITH_MANAGEMENT_KEY = "your-token"
   FLAGSMITH_PROJECT_ID = "12345"
   FLAGSMITH_ENVIRONMENT_KEY = "your-client-env-key"
   GEMINI_API_KEY = "your-gemini-key"
   GEMINI_MODEL = "gemini-2.0-flash"
   ```
4. Click **Deploy**. Copy the public URL into the Devpost submission.

Secrets set in the dashboard are read through `os.environ`, which `core/config.py` already uses. No code change is needed.

## 3. After deploying
- Run the Flagsmith check locally first, so the live app and the check use the same keys.
- Streamlit Cloud's storage is temporary. The demo data resets on restart, which is fine for judging.
