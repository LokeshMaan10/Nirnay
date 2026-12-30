"use client";

import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import {
  ApiError,
  fillIn,
  getQueue,
  getRequest,
  getStats,
  login,
  type QueueItem,
  review,
  type ReviewDetail,
  type Said,
  type Stats,
  type Verdict,
} from "@/lib/api";
import { CardFacts, Messages, SlowNotice } from "../parts";

const when = (time: string) =>
  new Date(time).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });

// The start of every message about a decline. Not repeated in the list of reasons.
const DECLINED = "A person looked at your request and declined it. ";

function howLong(since: string, now: number) {
  const minutes = Math.max(0, Math.floor((now - new Date(since).getTime()) / 60_000));
  if (minutes < 1) return "less than a minute";
  const [count, unit] =
    minutes < 60
      ? [minutes, "minute"]
      : minutes < 48 * 60
        ? [Math.floor(minutes / 60), "hour"]
        : [Math.floor(minutes / (24 * 60)), "day"];
  return `${count} ${unit}${count === 1 ? "" : "s"}`;
}

// The token is only kept in memory: reloading the page means signing in again.
export default function Reviewer() {
  const [token, setToken] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (token) return <Queue token={token} onSignOut={() => setToken(null)} />;
  return (
    <form
      className="box narrow"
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
  const [stats, setStats] = useState<Stats | null>(null);
  const [loadedAt, setLoadedAt] = useState(0);
  const [open, setOpen] = useState<ReviewDetail | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let ignore = false;
    getQueue(token)
      .then((list) => {
        if (ignore) return;
        setItems(list);
        setLoadedAt(Date.now());
      })
      .catch((e: Error) => {
        if (!ignore) setError(e.message);
      });
    void getStats(token).then((now) => {
      if (!ignore) setStats(now);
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

  /** Every step answers with the new state of the request. After a conflict, get it again. */
  async function change(id: number, step: Promise<ReviewDetail>) {
    setError(null);
    try {
      setOpen(await step);
    } catch (e) {
      fail(e);
      if (e instanceof ApiError && e.status === 409) void getRequest(token, id).then(setOpen, fail);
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
      {stats && <Counters stats={stats} now={loadedAt} />}
      <div className="columns">
        <section className="box" aria-label="Queue">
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
                  </strong>
                  {item.customer && <span>{item.customer}</span>}
                  <span className="count">{item.why}</span>
                  <span className="count">
                    Waiting for {howLong(item.waiting_since ?? item.created_at, loadedAt)}
                  </span>
                  {item.band && <span className="tag">Risk band {item.band}</span>}
                </button>
              </li>
            ))}
          </ul>
        </section>
        {/* The key gives every request its own empty note. */}
        {open && (
          <Detail
            key={open.id}
            request={open}
            onDecide={(verdict) => change(open.id, review(token, open.id, verdict))}
            onFillIn={(name, value) => change(open.id, fillIn(token, open.id, name, value))}
          />
        )}
      </div>
    </>
  );
}

function Detail(props: {
  request: ReviewDetail;
  onDecide: (verdict: Verdict) => Promise<void>;
  onFillIn: (name: string, value: string) => Promise<void>;
}) {
  const { request } = props;
  const { summary = [], checks = [], to_check = [], says = [], history = [] } = request;
  const isOpen = request.buttons.length > 0;

  // Go to the request when it is opened and again when it is finished: on a phone it is below
  // the queue, and with a keyboard the pressed button is gone.
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => headingRef.current?.focus(), [isOpen]);

  const account = (
    <>
      <CardFacts card={request.card} />
      <dl className="facts">
        <dt>Address changed</dt>
        <dd>{request.address_changed_on ?? "never"}</dd>
        <dt>Earlier new cards</dt>
        <dd>{request.replaced_on.join(", ") || "none"}</dd>
      </dl>
    </>
  );

  return (
    <section aria-label="Request">
      <Box>
        <h2 ref={headingRef} tabIndex={-1}>
          #{request.id} {request.title}
        </h2>
        <p>{request.customer}</p>
        {request.limit_change && (
          <p className="change">
            <strong>{request.limit_change.text}</strong> {request.limit_change.times}
          </p>
        )}
        <p>
          <strong>Why it is here:</strong> {request.why}
        </p>
        {!isOpen && (
          <p className="waiting" role="status">
            Finished: {request.outcome}
            {checks.length > 0 && ". The facts and rules below are from the moment of the decision."}
          </p>
        )}
      </Box>

      <Box title="Key facts">
        {summary.length > 0 ? (
          <>
            <dl className="facts summary">
              {summary.map((fact) => (
                <Fragment key={fact.label}>
                  <dt>{fact.label}</dt>
                  <dd>
                    {fact.value}
                    {typeof fact.share === "number" && <Bar share={fact.share} />}
                  </dd>
                </Fragment>
              ))}
            </dl>
            <details>
              <summary>Whole account today</summary>
              {account}
            </details>
          </>
        ) : (
          account
        )}
      </Box>

      {request.risk && (
        <Box title={`Risk band: ${request.risk.band}`}>
          <p>{request.support_line}</p>
          <Reasons title="Raises the risk" items={request.risk.raises} />
          <Reasons title="Lowers the risk" items={request.risk.lowers} />
          {request.risk.note && <p>{request.risk.note}</p>}
        </Box>
      )}
      {request.is_limit_increase && !request.risk && (
        <Box title="Risk">
          <p>The risk model is not available for this request.</p>
        </Box>
      )}

      {checks.length > 0 && (
        <Box title="The bank's rules">
          <ul className="checks">
            {checks.map((check) => (
              <li key={check.text}>
                <span className="state">
                  <span className={`tag ${STATES[check.state].look}`}>
                    <span aria-hidden="true">{STATES[check.state].sign}</span>{" "}
                    {STATES[check.state].words}
                  </span>
                </span>
                <span>{check.text}</span>
              </li>
            ))}
          </ul>
        </Box>
      )}

      {to_check.length > 0 && (
        <Box title="What to check">
          <ul className="plain">
            {to_check.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </Box>
      )}

      {says.length > 0 && (
        <Box title="What the customer says (not checked)">
          <dl className="says">
            {says.map((line) => (
              <div key={line.question}>
                <dt>{line.question}</dt>
                <dd>
                  {SAID[line.state] ??
                    (line.state === "own_words" ? `“${line.answer}” (own words)` : line.answer)}
                </dd>
              </div>
            ))}
          </dl>
        </Box>
      )}

      <Box title="Conversation">
        <Messages messages={request.messages} />
      </Box>

      {history.length > 0 && (
        <Box title="Earlier requests in this chat">
          <ul className="plain">
            {history.map((item) => (
              <li key={item.id}>
                #{item.id} {item.title}: {item.outcome}, {when(item.created_at)}
              </li>
            ))}
          </ul>
        </Box>
      )}

      {request.missing && (
        <Box title="Fill in what is missing">
          {/* After the kind of request, the next missing detail gets its own empty form. */}
          <FillIn
            key={request.missing.name}
            missing={request.missing}
            onFillIn={props.onFillIn}
          />
        </Box>
      )}

      {isOpen && (
        <Box title="Your decision">
          <Decide request={request} onDecide={props.onDecide} />
        </Box>
      )}

      <Box>
        <details>
          <summary>Audit log</summary>
          <AuditTable rows={request.audit} />
        </details>
      </Box>
    </section>
  );
}

function Box({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <div className="box">
      {title && <h3>{title}</h3>}
      {children}
    </div>
  );
}

/** Only a picture of the number beside it. One colour, because red or green would be advice. */
function Bar({ share }: { share: number }) {
  return (
    <span className="bar" aria-hidden="true">
      <span style={{ width: `${Math.min(1, Math.max(0, share)) * 100}%` }} />
    </span>
  );
}

function Counters({ stats, now }: { stats: Stats; now: number }) {
  const { oldest_waiting_since: oldest, without_person: alone, handled } = stats;
  const counters = [
    { label: "Waiting now", value: stats.waiting },
    { label: "Longest wait", value: oldest ? howLong(oldest, now) : "nobody is waiting" },
    { label: "Decided by a person, last 24 hours", value: stats.decided_by_person },
    {
      label: "Finished without a person, last 24 hours",
      value: handled === 0 ? "none yet" : `${alone} of ${handled}`,
    },
  ];
  return (
    <section aria-label="Activity">
      <dl className="counters">
        {counters.map((c) => (
          <div key={c.label} className="box">
            <dt>{c.label}</dt>
            <dd>{c.value}</dd>
          </div>
        ))}
      </dl>
      <p className="count">Demo activity, not a test result.</p>
    </section>
  );
}

// Without an answer. In all other cases the answer itself is shown.
const SAID: Partial<Record<Said["state"], string>> = {
  skipped: "skipped",
  open: "still answering",
  none: "not answered",
};

const STATES = {
  ok: { sign: "✓", words: "Rule met", look: "good" },
  person: { sign: "!", words: "Needs a person", look: "care" },
  against: { sign: "✕", words: "Policy says no", look: "bad" },
  unknown: { sign: "?", words: "Can't be checked", look: "" },
};

function FillIn(props: {
  missing: NonNullable<ReviewDetail["missing"]>;
  onFillIn: (name: string, value: string) => Promise<void>;
}) {
  const { name, question, options, above, at_most: atMost } = props.missing;
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const inRupees = (n: number | null) => (n ?? 0).toLocaleString("en-IN");
  const digits = value.replace(/[\s,]/g, ""); // "90,000" is fine too
  const fits =
    options.length > 0
      ? value !== ""
      : /^[0-9]+$/.test(digits) && Number(digits) > (above ?? 0) && Number(digits) <= (atMost ?? 0);

  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        await props.onFillIn(name, options.length > 0 ? value : String(Number(digits)));
        setBusy(false);
      }}
    >
      {options.length > 0 ? (
        <fieldset>
          <legend>{question}</legend>
          {options.map((o) => (
            <label key={o.value} className="choice">
              <input
                type="radio"
                name={name}
                value={o.value}
                checked={value === o.value}
                onChange={() => setValue(o.value)}
              />
              {o.label}
            </label>
          ))}
        </fieldset>
      ) : (
        <>
          <label htmlFor="fill-in">
            {question} Above {inRupees(above)}, at most {inRupees(atMost)} rupees.
          </label>
          <input
            id="fill-in"
            inputMode="numeric"
            maxLength={12}
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
        </>
      )}
      <p className="buttons">
        <button type="submit" className="quiet" disabled={busy || !fits}>
          Fill in
        </button>
      </p>
      <p className="count">Only what the customer told you. This does not decide the request yet.</p>
    </form>
  );
}

function Decide(props: {
  request: ReviewDetail;
  onDecide: (verdict: Verdict) => Promise<void>;
}) {
  const { request } = props;
  const reasons = request.decline_reasons ?? [];
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState<string | null>(null); // nothing is chosen beforehand
  const reasonsRef = useRef<HTMLFieldSetElement>(null);
  useEffect(() => reasonsRef.current?.focus(), [declining]); // the pressed button is gone
  const message = reasons.find((r) => r.key === reason)?.message;
  const labels = { approve: "Approve", decline: "Decline", close: "Close with this note" };

  async function send(action: string, declineReason?: string) {
    setBusy(true);
    await props.onDecide({ action, note: note.trim(), decline_reason: declineReason });
    setBusy(false);
  }

  return (
    <>
      <p>
        <strong>Approving would:</strong>{" "}
        {request.action ?? (request.missing
            ? "nothing yet. Fill in what is missing first, or close the request."
            : "nothing. It is not clear what to do, so it can only be closed.")}
      </p>
      {request.obstacle && <p className="error">Approving is not possible: {request.obstacle}.</p>}
      <label htmlFor="note">Note (required, only for the bank)</label>
      <textarea
        id="note"
        rows={2}
        maxLength={2000}
        value={note}
        onChange={(e) => setNote(e.target.value)}
      />
      {declining ? (
        <fieldset ref={reasonsRef} tabIndex={-1}>
          <legend>Why do you decline? The customer reads this.</legend>
          {reasons.map((r) => (
            <label key={r.key} className="choice">
              <input
                type="radio"
                name="reason"
                value={r.key}
                checked={reason === r.key}
                onChange={() => setReason(r.key)}
              />
              {r.message.replace(DECLINED, "")}
            </label>
          ))}
          {reason === "other" && <p>Please explain the reason in the note.</p>}
          {message && (
            <p className="sms" aria-live="polite">
              <strong>The customer will read:</strong> {message}
            </p>
          )}
          <p className="buttons">
            <button
              type="button"
              disabled={busy || !note.trim() || !reason}
              onClick={() => void send("decline", reason ?? undefined)}
            >
              Decline and send this message
            </button>
            <button type="button" className="quiet" onClick={() => setDeclining(false)}>
              Back
            </button>
          </p>
        </fieldset>
      ) : (
        <p className="buttons">
          {request.buttons.map((action) => {
            const asksReason = action === "decline" && reasons.length > 0;
            return (
              <button
                key={action}
                type="button"
                className="quiet"
                disabled={
                  busy ||
                  (!asksReason && !note.trim()) ||
                  (action === "approve" && request.obstacle !== null)
                }
                onClick={() => (asksReason ? setDeclining(true) : void send(action))}
              >
                {labels[action]}
              </button>
            );
          })}
        </p>
      )}
    </>
  );
}

function AuditTable({ rows }: { rows: ReviewDetail["audit"] }) {
  return (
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
          {rows.map((row, i) => (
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
