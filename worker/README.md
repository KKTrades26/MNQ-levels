# Workers

## Quote helper (`worker.js`)

Existing free Cloudflare Worker used by the site for Yahoo quotes, charts, search, and news.
Live URL: `https://empty-hill-c668mnq-helper.keyaank28.workers.dev`

## Live cron (`live-cron.js`) — Keyaan setup

GitHub's `*/5` schedule is often late. This free Worker checks `live.json` every 5 minutes and, if news is older than 8 minutes, calls GitHub `workflow_dispatch` on **Update live**. It stays $0 on the Workers free plan.

The quote Worker does **not** need this token. This is a separate Worker so a missed deploy cannot break quotes.

### 1. Create a GitHub token

1. GitHub → Settings → Developer settings → Personal access tokens.
2. Fine-grained token, repo `KKTrades26/MNQ-levels` only.
3. Permissions: **Actions: Read and write**. Contents can stay read-only.
4. Copy the token once. Do not paste it into the repo or chat.

Classic token alternative: `workflow` scope (or `repo` on a private repo). This repo is public, so `workflow` is enough.

### 2. Deploy the Worker

Dashboard:

1. Cloudflare → Workers & Pages → Create → Worker named `mnq-live-cron`.
2. Paste `worker/live-cron.js` and deploy.
3. Settings → Variables and Secrets → add secret `GITHUB_TOKEN`.
4. Settings → Triggers → Cron Triggers → add `*/5 * * * *`.

Wrangler (from the repo root, after `npm install`):

```
npx wrangler secret put GITHUB_TOKEN --config worker/wrangler-live-cron.jsonc
npx wrangler deploy --config worker/wrangler-live-cron.jsonc
```

### 3. Check it

Open the Worker URL. You should see JSON with `updated_et` and `ageMin`.
The public URL is read-only. Only the cron trigger can call GitHub `workflow_dispatch`.
If `ageMin` is over 8, the next cron should start **Update live** on GitHub.

Until this Worker is deployed with the token, the site still updates from GitHub's own 24/7 `*/5` cron, which can lag.
