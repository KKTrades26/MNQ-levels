# Portfolio sync setup (optional)

The Portfolio page works with no login and no Cloudflare setup. Holdings stay on that phone or computer.

Do this only if you want the same holdings on your PC and phone. Use **your own** free Cloudflare account. Do not paste any token, password, or passcode into this repo, a chat, or email.

## What you get

- You pick a **username** (3 to 20 letters, numbers, or underscore) and a **passcode** (12 to 128 characters; a short sentence is best).
- The browser turns those into a lock. Only scrambled data is stored.
- **Create a login** claims that username. If someone already took it, the page says so.
- **I have a login** opens the same holdings on another device.
- Nobody can reset a forgotten passcode. Keep a backup with **Copy my portfolio**.

## 1. Create a storage box

1. Open [https://dash.cloudflare.com](https://dash.cloudflare.com) and sign in.
2. On the left, open **Storage & databases** → **KV**.
3. Click **Create a namespace**.
4. Name it `mnq-portfolio-sync` and create it.

## 2. Create the Worker

1. On the left, open **Compute** → **Workers & Pages**.
2. Click **Create** → **Worker**.
3. Name it `mnq-portfolio-sync` and deploy the starter.
4. Click **Edit code**.
5. Delete the starter code.
6. Open `worker/portfolio-sync.js` from this repo, copy **all** of it, and paste it into the editor.
7. Click **Deploy**.

## 3. Connect the storage box

1. Open the `mnq-portfolio-sync` Worker.
2. Go to **Settings** → **Bindings** (or **Variables and Bindings**).
3. Add a **KV namespace** binding.
4. Variable name: `PORTFOLIO` (exactly that spelling).
5. KV namespace: `mnq-portfolio-sync`.
6. Save and deploy again if it asks.

## 4. Put the Worker URL on the page

1. Copy the Worker URL. It looks like `https://mnq-portfolio-sync.<your-subdomain>.workers.dev`.
2. Open the Portfolio page on your site.
3. Paste that URL into **Sync Worker URL** and save it on that device.
4. Repeat step 3 on your phone.

You can also paste the URL into `docs/portfolio-config.js` as `window.MNQ_PORTFOLIO_SYNC = "https://..."` and commit that one line. The URL is not a secret. Never put a passcode there.

## 5. Create the login once

1. On the first device, open **Create a login**.
2. Pick a username and a passcode of 12 to 128 characters. Type the passcode twice.
3. On the other device, open **I have a login** and use the same username and passcode.

If you forget the passcode, that cloud copy cannot be opened. Use **Copy my portfolio** and keep the backup somewhere safe.

## Check it

Open the Worker URL in a browser. You should see `{"ok":true,"service":"mnq-portfolio-sync"}`.

The quote Worker used for prices is separate. This sync Worker does not need a GitHub token.
