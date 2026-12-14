# Aarav Assistant

A Flask-based personal AI website with a Grok-compatible chat backend, account login, Teacher classroom, quizzes, puzzles, riddles, jokes, browser voice studio, owner uploads, media viewer and music library.

## Project files
- `app.py` – Flask backend, accounts, sessions, owner authentication, uploads and AI chat.
- `templates/entry.html` – private website password screen.
- `templates/index.html` – main application pages.
- `static/css/style.css` – responsive dark-blue styling.
- `static/js/app.js` – chat, classroom, fun zone, voice settings, media and music controls.
- `requirements.txt` – Python dependencies.
- `render.yaml` – Render deployment configuration.
- `.env.example` – environment variable names and placeholders.

## Run locally
1. Install Python 3.12.
2. Run `pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and set private values (or set environment variables in your shell/host).
4. Run `python app.py` and open `http://127.0.0.1:5000`.

Flask does not automatically load `.env`; use your host's Environment settings or install/configure python-dotenv if you want local `.env` loading.

## Render
Upload the **contents** of this project folder to the root of your GitHub repository (not just the ZIP). Render build command: `pip install -r requirements.txt`; start command: `gunicorn app:app`.

Set these Environment variables in Render:
- `ENTRY_PASSWORD` – private website entry password.
- `OWNER_PASSWORD` – a different, private Owner Panel password.
- `SECRET_KEY` – long random secret.
- `AI_API_URL` – `https://api.x.ai/v1/chat/completions`.
- `AI_API_KEY` – your private xAI API key.
- `AI_MODEL` – a model ID currently available to your xAI account (check xAI's current model documentation).

Never put API keys or passwords in frontend files or commit them to GitHub. API usage may cost money and is separate from a ChatGPT subscription.

## Important limitations
- Male/female/child/boy/personality voice labels are voice styles, not guaranteed real human voice identities. The browser uses installed speech voices and pitch/speed adjustments. Available voices vary by Android/browser.
- The site cannot force-open every installed Android app. The included YouTube search helper opens a browser search page.
- Music playback is for files uploaded by the owner. Only upload/play music you have rights or permission to use. There is no music download feature.
- Uploaded files and SQLite data on a typical Render web service's local disk may be lost on redeploy/restart unless a persistent disk or external database/storage is configured. Set up persistent storage before relying on permanent uploads/accounts.
- The secret multi-touch Owner pattern is not implemented as secure authentication. Owner Panel actions require the server-side Owner password.

## Security
Use unique strong passwords, keep `SECRET_KEY` private, and do not share Owner credentials. This starter project is intended for personal testing; add HTTPS, rate limiting, backups, persistent storage and stronger production hardening before public use.
