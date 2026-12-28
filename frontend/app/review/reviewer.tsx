"use client";

import { useEffect, useState } from "react";
import {
  ApiError,
  getQueue,
  getRequest,
  login,
  type QueueItem,
  review,
  type ReviewDetail,
} from "@/lib/api";
import { CardFacts, Messages, SlowNotice } from "../parts";

const when = (time: string) =>
  new Date(time).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });

// The token is only kept in memory: reloading the page means signing in again.
export default function Reviewer() {
  const [token, setToken] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (token) return <Queue token={token} onSignOut={() => setToken(null)} />;
  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
          setToken(await login(password));
        } catch (e) {
          setError((e as Error).message);
        } finally {
          setPassword("");
          setBusy(false);
        }
      }}
    >
      <label htmlFor="password">Reviewer password</label>
      <input
        id="password"
        type="password"
        autoComplete="current-password"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      <p className="buttons">
        <button type="submit" disabled={!password || busy}>
          Sign in
        </button>
      </p>
      {busy && <SlowNotice />}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

function Queue({ token, onSignOut }: { token: string; onSignOut: () => void }) {
  const [items, setItems] = useState<QueueItem[] | null>(null);
  const [open, setOpen] = useState<ReviewDetail | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let ignore = false;
    getQueue(token)
      .then((list) => {
        if (!ignore) setItems(list);
      })
      .catch((e: Error) => {
        if (!ignore) setError(e.message);
      });
    return () => {
      ignore = true;
    };
  }, [token, refresh]);

  function fail(e: unknown) {
    if (e instanceof ApiError && e.status === 401) onSignOut(); // the 8 hours are over
    else setError((e as Error).message);
  }

  async function show(id: number) {
    setError(null);
    try {
      setOpen(await getRequest(token, id));
    } catch (e) {
      fail(e);
    }
  }

  async function decide(action: string, note: string) {
    if (!open) return;
    setError(null);
    try {
      setOpen(await review(token, open.id, action, note));
    } catch (e) {
      fail(e);
      if (e instanceof ApiError && e.status === 409) void getRequest(token, open.id).then(setOpen, fail);
    }
    setRefresh((n) => n + 1);
  }

  return (
    <>
      <p className="buttons">
        <button
          type="button"
          onClick={() => {
            setError(null);
            setRefresh((n) => n + 1);
          }}
        >
          Refresh
        </button>
        <button type="button" className="quiet" onClick={onSignOut}>
          Sign out
        </button>
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="columns">
        <section aria-label="Queue">
          <h2>Queue ({items?.length ?? "…"})</h2>
          {items?.length === 0 && <p>Nothing is waiting.</p>}
          <ul className="queue">
            {items?.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  className={open?.id === item.id ? "item chosen" : "item"}
                  onClick={() => void show(item.id)}
                >
                  <strong>
                    #{item.id} {item.title}
                    {item.band && ` · risk band ${item.band}`}
                  </strong>
                  <span>{item.why}</span>
                  <span className="count">{when(item.created_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
        {/* The key gives every request its own empty note. */}
        {open && <Detail key={open.id} request={open} onDecide={decide} />}
      </div>
    </>
  );
}

function Detail(props: {
  request: ReviewDetail;
  onDecide: (action: string, note: string) => Promise<void>;
}) {
  const { request } = props;
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const labels = { approve: "Approve", decline: "Decline", close: "Close with this note" };

  return (
    <section aria-label="Request">
      <h2>
        #{request.id} {request.title}
      </h2>
      <p>
        <strong>Why it is here:</strong> {request.why}
      </p>

      {request.risk && (
        <div className="risk">
          <strong>Risk band: {request.risk.band}</strong>
          <p>{request.support_line}</p>
          <Reasons title="Raises the risk" items={request.risk.raises} />
          <Reasons title="Lowers the risk" items={request.risk.lowers} />
          {request.risk.note && <p>{request.risk.note}</p>}
        </div>
      )}
      {request.is_limit_increase && !request.risk && (
        <p className="risk">The risk model is not available for this request.</p>
      )}

      <h3>{request.customer}</h3>
      <CardFacts card={request.card} />
      <dl className="facts">
        <dt>Address changed</dt>
        <dd>{request.address_changed_on ?? "never"}</dd>
        <dt>Earlier new cards</dt>
        <dd>{request.replaced_on.join(", ") || "none"}</dd>
      </dl>
      <Messages messages={request.messages} />

      {request.buttons.length > 0 ? (
        <>
          <p>
            <strong>Approving would:</strong>{" "}
            {request.action ?? "nothing. It is not clear what to do, so it can only be closed."}
          </p>
          {request.obstacle && <p className="error">{request.obstacle}. Please decline.</p>}
          <label htmlFor="note">Note (required, only for the bank)</label>
          <textarea
            id="note"
            rows={2}
            maxLength={2000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <p className="buttons">
            {request.buttons.map((action) => (
              <button
                key={action}
                type="button"
                className={action === "approve" ? undefined : "quiet"}
                disabled={
                  busy || !note.trim() || (action === "approve" && request.obstacle !== null)
                }
                onClick={async () => {
                  setBusy(true);
                  await props.onDecide(action, note.trim());
                  setBusy(false);
                }}
              >
                {labels[action]}
              </button>
            ))}
          </p>
        </>
      ) : (
        <p className="waiting">Finished: {request.outcome}</p>
      )}

      <h3>Audit log</h3>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Time</th>
              <th>Who</th>
              <th>Tier</th>
              <th>Outcome</th>
              <th>Next step</th>
              <th>Reason</th>
              <th>Note</th>
            </tr>
          </thead>
          <tbody>
            {request.audit.map((row, i) => (
              <tr key={i}>
                <td>{when(row.created_at)}</td>
                <td>{row.actor}</td>
                <td>{row.tier}</td>
                <td>{row.outcome ?? "open"}</td>
                <td>{row.next_step}</td>
                <td>
                  {row.reason}
                  {row.trust_reason && ` (${row.trust_reason})`}
                </td>
                <td>{row.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Reasons({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <>
      {title}:
      <ul>
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </>
  );
}
