# Deploying Nirnay

The backend runs on Render, the page on Vercel, the database on Neon. All three
are free plans. Do the steps in this order, because each one needs an address
from the one before.

Never put a connection string in a file that git tracks, in a chat, or in a
screenshot. It contains the database password.

## 1. Neon: get the production connection string

| Neon branch | Used by |
|---|---|
| main (Neon may have named it `production`) | the live site on Render |
| dev | your laptop, through `backend/.env` |

1. Open the project in the Neon console and click **Connect**.
2. Choose the **main** branch, not dev.
3. Turn **Connection pooling** off, so the host has no `-pooler` in it.
4. Copy the connection string. It starts with `postgresql://`.

You don't create any tables. The backend does that when it starts.

## 2. Render: the backend

1. In the Render dashboard choose **New > Blueprint** and connect the GitHub
   repository. Render finds `render.yaml` and shows one free web service,
   `nirnay-api`, in Singapore. Check the region: it cannot be changed later.
2. Fill in the two values it asks for:
   - `DATABASE_URL`: the main-branch string from step 1
   - `FRONTEND_ORIGINS`: `http://localhost:3000` for now; step 4 replaces it
3. Apply, and wait for the service to be **Live**. The log should show the
   migration running and `inserted 3 placeholder customers`.
4. Copy the service address, which looks like `https://<name>.onrender.com`.
5. Open `<that address>/health`. It must show `{"status":"ok","db":"ok"}`.
   `"db":"down"` means `DATABASE_URL` is wrong.

## 3. Vercel: the page

1. Choose **Add New > Project** and import the same repository.
2. Set **Root Directory** to `frontend`. The framework should show as Next.js.
3. Add one environment variable, `NEXT_PUBLIC_API_URL`, with the Render address
   from step 2.
4. Deploy, then copy the production address, which looks like
   `https://<name>.vercel.app`.

`NEXT_PUBLIC_API_URL` is built into the page. If you change it later, you must
redeploy on Vercel before it has any effect.

## 4. Render again: allow the page to call the backend

1. In the Render service open **Environment** and set `FRONTEND_ORIGINS` to the
   Vercel production address. Include `https://` and leave out the trailing `/`.
   To allow several addresses, separate them with commas.
2. Save, and let Render redeploy.

Until this is done, the browser blocks the page's requests and the page says the
service is unavailable. Vercel's per-commit preview addresses are not in the
list, so use the production address.

## 5. Check that Phase 1 is done

1. Open the Vercel address. The first request can take about a minute, because
   the free backend sleeps after 15 idle minutes.
2. Pick a customer and send a message you will recognise. The reply is
   "Message received. Nirnay can't act on requests yet."
3. In Neon open the **SQL Editor**, choose the **main** branch, and run:

   ```sql
   SELECT m.id, c.customer_id, m.role, m.text, m.created_at
   FROM messages m
   JOIN conversations c ON c.id = m.conversation_id
   ORDER BY m.id DESC
   LIMIT 10;
   ```

4. Your message and the reply are the two newest rows. Phase 1 is done.

## If something goes wrong

| What you see | Likely cause |
|---|---|
| Render deploy fails with `DATABASE_URL is not set` | The value was not saved in the Render dashboard |
| `/health` shows `"db":"down"` | Wrong connection string, or Neon is unreachable |
| `/health` is fine but the page says the service is unavailable | `FRONTEND_ORIGINS` doesn't match the Vercel address exactly, or `NEXT_PUBLIC_API_URL` is wrong |
| The page works but the rows are missing in Neon | You are looking at the dev branch |
