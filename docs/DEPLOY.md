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
2. Fill in the values it asks for:
   - `DATABASE_URL`: the main-branch string from step 1
   - `FRONTEND_ORIGINS`: `http://localhost:3000` for now; step 4 replaces it
   - `REVIEWER_PASSWORD`: a new, long password for the reviewer page
3. Apply, and wait for the service to be **Live**. The log should show the
   migrations running and `8 invented demo customers are ready`.
4. Copy the service address, which looks like `https://<name>.onrender.com`.
5. Open `<that address>/health`. It must show `"db":"ok"`, and
   `"ok"` for both models. `"db":"down"` means `DATABASE_URL` is wrong.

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

## 5. Updating a service that already exists

Render only asks for `sync: false` values when a Blueprint is created
([Render's docs](https://render.com/docs/blueprint-spec)). So a new value has to
be added by hand, **before** the new version is merged into `main`:

1. Open the Render dashboard, then the service `nirnay-api`, then
   **Environment** in the menu on the left.
2. Choose **Add Environment Variable**. Name: `REVIEWER_PASSWORD`. Value: a new,
   long password that you use nowhere else.
3. Add a second one. Name: `SESSION_SECRET`. Value: choose **Generate**, or paste
   the output of `python -c "import secrets; print(secrets.token_hex(32))"`.
   Render's docs only suggest that it would create this one by itself.
4. Save.

If one of the two is missing, `/review` says it is switched off. Everything else
works. Changing `SESSION_SECRET` signs every reviewer out.

### The language model (Groq)

Without a key, Nirnay reads messages with its word rules only, and everything works.

1. Before the key is used for visitors: in the Groq console open **Settings**, then
   **Data Controls**, and switch on **Zero Data Retention**
   ([direct link](https://console.groq.com/settings/data-controls)). Groq says that it
   keeps no messages by default, but it may log them for up to 30 days to look into
   errors or abuse. This setting stops that too.
2. In Render add `GROQ_API_KEY`. Never put it into a file of the project.
3. Optional: `LLM_A_DAY`, the calls a day for each model (80 if it is missing; Groq's
   free plan allows 100).
4. `/health` then shows `"reader":"on"`. It does not call Groq, so it can't tell you if
   the key is right. For that, look for `Reader: ... used` in Render's log.

5. `LLM_ANSWERS` stays `off`. It lets Groq also write answers about the rules, and those missed a pass mark.
   `/health` shows `"answers":"off"`.

**Emergency switch:** set `LLM_READER` to `off` and save. Render starts the service
again, and no message is sent to Groq any more.

Merging into `main` starts both deployments. Render runs the new migration, which
adds tables and columns and deletes nothing. The page and the backend don't
finish at the same moment, so the page can show an error for a few minutes.

### The RBI rules

Their text is not in git. Without it Nirnay only knows its own policy. Once, on the laptop:

1. `python rag/build.py FOLDER rbi` writes `models/passages_rbi.json` (FOLDER holds the saved RBI page).
2. In `backend/`, with `DATABASE_URL` set to the production database for this one command:
   `python scripts/load_documents.py`. It must say that 156 passages are in the database.
3. Restart the service in Render. It reads the text when it starts.

## 6. Check that it works

1. Open `<backend address>/health`: `db`, `intent`, `risk`, `attack` and `search` must all be `ok`.
   If `risk` is `unavailable`, the server may be missing the system library
   `libgomp`. The chat still works, but the reviewer sees no risk band.
2. Open the Vercel address. The first request can take about a minute, because
   the free backend sleeps after 15 idle minutes.
3. Choose demo customer 1, ask for a refund of the late fee, and say yes. Then
   choose customer 3 and ask for a refund of the annual fee: it waits for a person.
4. Open `<page address>/review`, sign in and decide about that request. The chat
   shows the answer within 15 seconds.
5. In Neon open the **SQL Editor**, choose the **main** branch, and run:

   ```sql
   SELECT id, request_id, actor, tier, outcome, next_step, reason, created_at
   FROM audit_log
   ORDER BY id DESC
   LIMIT 10;
   ```

   Every step you just did is there.
6. From two different networks (for example Wi-Fi and a phone hotspot), check that
   the limit of 10 new chats an hour counts separately. The backend reads the
   visitor's address from the header `CF-Connecting-IP`, and Render's docs don't
   promise that header. If it is missing, everybody shares one limit.

### LangGraph

Off unless `AGENT_LAYER` is `langgraph` in Render. Look at `memory_mb` in `/health` first (Render shows memory only on paid plans): it needs about 21 MB more. `/health`
shows `"agent":"langgraph"` when it runs. The chat behaves the same with and without it.

## 7. Switch something off, or go back

Try a switch first. In Render, **Environment**:

| Problem | Value |
|---|---|
| The language model misbehaves | `LLM_READER` = `off` |
| The server runs out of memory | `LOAD_MODELS` = `intent,risk,attack` (the search then compares words) |

**Render's rollback alone does not work after a migration:** the old version does not know the new database
and refuses to start. First step the database back, with the *newer* code and `DATABASE_URL` set to the production
database for this one command, in `backend/`: `alembic downgrade 0003` (the number is the last migration of the
version you go back to). Then roll back in Render at once. Old requests and messages stay. Lost are the
sources below answers, saved answers, the documents, and which choices a built customer had.

## If something goes wrong

| What you see | Likely cause |
|---|---|
| Render deploy fails with `DATABASE_URL is not set` | The value was not saved in the Render dashboard |
| Render deploy fails with `Can't locate revision` | An older version was started on a newer database, see section 7 |
| `/health` shows `"search":"unavailable"` | The build did not download the search model. The search compares words until it is fixed |
| `/health` shows `"db":"down"` | Wrong connection string, or Neon is unreachable |
| `/health` is fine but the page says the service is unavailable | `FRONTEND_ORIGINS` doesn't match the Vercel address exactly, or `NEXT_PUBLIC_API_URL` is wrong |
| `/review` says it is switched off | `REVIEWER_PASSWORD` or `SESSION_SECRET` is missing in Render |
| The page works but the rows are missing in Neon | You are looking at the dev branch |
