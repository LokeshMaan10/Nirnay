"use client";

import { Fragment, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  changeChat,
  fillIn,
  getQueue,
  getRequest,
  getStats,
  login,
  type Passage,
  type QueueItem,
  review,
  type ReviewDetail,
  type Said,
  searchRules,
  shortAnswer,
  type Stats,
  type Verdict,
  writeToCustomer,
} from "@/lib/api";
import { CardFacts, Messages, Rules, SlowNotice, useNews } from "../parts";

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

/** A slow answer must not replace a newer one, or a request that was opened in the meantime. */
function newer(now: ReviewDetail | null, news: ReviewDetail) {
  if (now?.id !== news.id) return now;
  const isOlder =
    news.messages.length < now.messages.length || news.audit.length < now.audit.length;
  return isOlder ? now : news;
}

// The token is only kept in memory: reloading the page means signing in again.
export default function Reviewer() {
  const [token, setToken] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const signOut = useCallback(() => setToken(null), []);

  if (token) return <Queue token={token} onSignOut={signOut} />;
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
  const [refresh, setRefresh] = useState(0); // counts up to load the queue again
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
        if (ignore) return;
        if (e instanceof ApiError && e.status === 401) onSignOut();
        else setError(e.message);
      });
    void getStats(token).then((now) => {
      if (!ignore) setStats(now);
    });
    return () => {
      ignore = true;
    };
  }, [token, refresh, onSignOut]);

  // The queue and the counters stay fresh by themselves. The open request is not touched.
  useNews(() => setRefresh((n) => n + 1), false, 0);

  function fail(e: unknown) {
    if (e instanceof ApiError && e.status === 401) onSignOut(); // the 8 hours are over
    else setError((e as Error).message);
  }

  function signOutIfOver(e: unknown) {
    if (e instanceof ApiError && e.status === 401) onSignOut();
  }

  async function show(id: number) {
    setError(null);
    try {
      setOpen(await getRequest(token, id));
    } catch (e) {
      fail(e);
    }
  }

  // While somebody writes with the customer, look for new messages.
  const look = () => {
    if (!open) return;
    getRequest(token, open.id).then((news) => setOpen((now) => newer(now, news)), signOutIfOver);
  };
  useNews(open && open.buttons.length > 0 ? look : null, open?.person_here === true, 0);

  /**
   * Every step answers with the new state of the request. After a conflict, get it again.
   * Says if it worked.
   */
  async function change(id: number, step: Promise<ReviewDetail>) {
    let worked = true;
    setError(null);
    try {
      const news = await step;
      setOpen((now) => newer(now, news));
    } catch (e) {
      worked = false;
      fail(e);
      if (e instanceof ApiError && e.status === 409) void getRequest(token, id).then(setOpen, fail);
    }
    setRefresh((n) => n + 1);
    return worked;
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
      <SearchRules token={token} onSignOut={onSignOut} />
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
                  {item.person_here && <span className="tag here">You are in this chat</span>}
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
            onChat={(action) => change(open.id, changeChat(token, open.id, action))}
            onWrite={(id, text) => change(open.id, writeToCustomer(token, open.id, id, text))}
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
  onChat: (action: "take_over" | "give_back") => Promise<boolean>;
  onWrite: (clientId: string, text: string) => Promise<boolean>;
  onDecide: (verdict: Verdict) => Promise<boolean>;
  onFillIn: (name: string, value: string) => Promise<boolean>;
}) {
  const { request } = props;
  const { summary = [], checks = [], to_check = [], says = [], history = [] } = request;
  const isOpen = request.buttons.length > 0;

  // Go to the request when it is opened and again when it is finished: on a phone it is below
  // the queue, and with a keyboard the pressed button is gone. But never take somebody away
  // from what they are doing, when another person has finished it.
  const headingRef = useRef<HTMLHeadingElement>(null);
  const isNew = useRef(true);
  useEffect(() => {
    if (isNew.current || document.activeElement === document.body) headingRef.current?.focus();
    isNew.current = false;
  }, [isOpen]);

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
                <div>
                  {check.text}
                  {check.rules && check.rules.length > 0 && <Rules passages={check.rules} />}
                </div>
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
        <Messages messages={request.messages} steady={request.person_here} />
        {/* It stays there when Nirnay takes over again, so that a half-written text is kept. */}
        {isOpen && request.person_here !== undefined && (
          <Write here={request.person_here} onChat={props.onChat} onWrite={props.onWrite} />
        )}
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

/**
 * Finds rules, never says what to decide. The field starts empty and only what the reviewer types
 * is sent, so nothing about a customer goes out by itself.
 */
function SearchRules({ token, onSignOut }: { token: string; onSignOut: () => void }) {
  const [text, setText] = useState("");
  const [asked, setAsked] = useState(""); // the question that the passages belong to
  const [found, setFound] = useState<{ is_found: boolean; passages: Passage[]; can_write?: boolean } | null>(null);
  const [short, setShort] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const question = text.trim();

  async function run(step: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await step();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onSignOut();
      else setError((e as Error).message);
    }
    setBusy(false);
  }

  return (
    <details className="box search">
      <summary>Search the rules</summary>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!question || busy) return;
          void run(async () => {
            const news = await searchRules(token, question);
            setFound(news);
            setAsked(question);
            setShort(null);
          });
        }}
      >
        <label htmlFor="rules">Your question</label>
        <div className="row">
          <input
            id="rules"
            type="search"
            maxLength={300}
            value={text}
            aria-describedby="rules-note"
            onChange={(e) => setText(e.target.value)}
          />
          <button type="submit" className="quiet" disabled={!question || busy}>
            Search
          </button>
        </div>
        <p className="count" id="rules-note">
          Nirnay policy and RBI rules. Please type no customer details. This does not say what to
          decide.
        </p>
      </form>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div role="status">
        {found && !found.is_found && (
          <p>
            {found.passages.length > 0
              ? "No rule clearly answers this. The closest ones:"
              : "No rule was found."}
          </p>
        )}
        {found && <Rules key={asked} passages={found.passages} withTitles />}
        {short && (
          <p className="sms">
            <strong>Written by a language model, check the passages:</strong> {short}
          </p>
        )}
        {short === "" && <p>No short answer is available. Please read the passages.</p>}
      </div>
      {found && (
        <p className="buttons">
          {found.is_found && found.can_write && short === null && (
            <button
              type="button"
              className="quiet"
              disabled={busy}
              onClick={() =>
                void run(async () => setShort((await shortAnswer(token, asked)).text ?? ""))
              }
            >
              Short answer (sends the question to Groq)
            </button>
          )}
          <button
            type="button"
            className="quiet"
            onClick={() => {
              setFound(null);
              setShort(null);
              setText("");
            }}
          >
            Clear
          </button>
        </p>
      )}
    </details>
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

/** The chat with the customer. Far from the private note, and in another colour. */
function Write(props: {
  here: boolean;
  onChat: (action: "take_over" | "give_back") => Promise<boolean>;
  onWrite: (clientId: string, text: string) => Promise<boolean>;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  // A message that got no answer keeps its id, so sending it again saves it only once.
  const failed = useRef<{ text: string; id: string } | null>(null);
  const trimmed = text.trim();
  // After a press the button is gone, so go on in the box, or at the other button.
  const pressed = useRef(false);
  const boxRef = useRef<HTMLTextAreaElement>(null);
  const takeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (pressed.current) (props.here ? boxRef : takeRef).current?.focus();
    pressed.current = false;
  }, [props.here]);

  async function change(action: "take_over" | "give_back") {
    pressed.current = true;
    setBusy(true);
    await props.onChat(action);
    setBusy(false);
  }

  if (!props.here) {
    return (
      <>
        <p className="buttons">
          <button
            ref={takeRef}
            type="button"
            className="quiet"
            disabled={busy}
            onClick={() => void change("take_over")}
          >
            Take over chat
          </button>
        </p>
        <p className="count">
          Then you write with the customer yourself, and Nirnay is silent.
          {trimmed && " Your unsent message is kept."}
        </p>
      </>
    );
  }
  return (
    <form
      className="write"
      onSubmit={async (e) => {
        e.preventDefault();
        const id = failed.current?.text === trimmed ? failed.current.id : crypto.randomUUID();
        setBusy(true);
        const worked = await props.onWrite(id, trimmed);
        failed.current = worked ? null : { text: trimmed, id };
        if (worked) setText("");
        setBusy(false);
      }}
    >
      <label htmlFor="write">Message to the customer. The customer will read this.</label>
      <textarea
        ref={boxRef}
        id="write"
        rows={3}
        maxLength={1000}
        value={text}
        readOnly={busy}
        onChange={(e) => setText(e.target.value)}
      />
      <p className="count">
        Words decide nothing: writing &quot;approved&quot; approves nothing. Only the buttons under
        &quot;Your decision&quot; do. After 15 minutes without a message from you, Nirnay is back.
      </p>
      <p className="buttons">
        <button type="submit" disabled={busy || !trimmed}>
          Send to customer
        </button>
        <button
          type="button"
          className="quiet"
          disabled={busy}
          onClick={() => void change("give_back")}
        >
          Give chat back to Nirnay
        </button>
      </p>
    </form>
  );
}

function FillIn(props: {
  missing: NonNullable<ReviewDetail["missing"]>;
  onFillIn: (name: string, value: string) => Promise<boolean>;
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
  onDecide: (verdict: Verdict) => Promise<boolean>;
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
  const [problem, setProblem] = useState<string | null>(null);
  const noteRef = useRef<HTMLTextAreaElement>(null);

  // Every button is active from the start: a grey one would push towards the others.
  async function send(action: string, declineReason?: string) {
    if (action === "decline" && !declineReason) {
      setProblem("Please choose a reason first.");
      reasonsRef.current?.focus();
      return;
    }
    if (!note.trim()) {
      setProblem("Please write a note first.");
      noteRef.current?.focus();
      return;
    }
    setProblem(null);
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
      {problem && (
        <p className="error" role="alert" id="note-problem">
          {problem}
        </p>
      )}
      <textarea
        ref={noteRef}
        aria-describedby={problem ? "note-problem" : undefined}
        id="note"
        rows={2}
        maxLength={2000}
        value={note}
        onChange={(e) => {
          setNote(e.target.value);
          setProblem(null);
        }}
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
                onChange={() => {
                  setReason(r.key);
                  setProblem(null);
                }}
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
              disabled={busy}
              onClick={() => void send("decline", reason ?? undefined)}
            >
              Decline and send this message
            </button>
            <button type="button" className="quiet" onClick={() => {
                setDeclining(false);
                setProblem(null);
              }}>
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
                disabled={busy || (action === "approve" && request.obstacle !== null)}
                onClick={() => {
                  if (!asksReason) return void send(action);
                  setProblem(null);
                  setDeclining(true);
                }}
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
