# Deploy: backend on Azure, short link on Vercel

Oracle Cloud was not possible, so the backend runs on Azure (App Service for Containers, or a small Linux VM
with `docker-compose.yml`). The Azure address is long, so a free Vercel project gives a short, easy link.

## 1. Backend on Azure
- Build from the `Dockerfile`. Keep ONE instance, "Always On" enabled (the reminder loop must not sleep).
- Persistent disk for the SQLite file (App Service: enable storage and mount it; VM: Docker volume).
- Copy the settings from `deploy.env.example`. Keep a private copy of `RAGRA_CREDENTIAL_KEY`.

## 2. Short link on Vercel
- Import this repo in Vercel (no build). `vercel.json` forwards every request to Azure.
- Edit the destination in `vercel.json` to your real `*.azurewebsites.net` address.
- Because Vercel proxies everything, cookies and sign-in stay on the Vercel address.

## 3. Use the Vercel address everywhere
- `RAGRA_WEB_BASE_URL=https://<your-app>.vercel.app`
- `RAGRA_OAUTH_REDIRECT_URI=https://<your-app>.vercel.app/<same callback path as before>`
- Add that redirect URI (and the `/account/google/callback` one) in Google Cloud Console.
- Both links open the same app; only the Vercel one should be shared.

## Watch-outs
- Vercel's proxy has a time limit per request; the chat polls, so it is fine, long streaming is not.
- The Azure link still works directly, but its sign-in cookie is separate.
