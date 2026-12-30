"use client";

import { useEffect, useRef, useState } from "react";
import {
  type Act,
  act,
  ApiError,
  type ChatSession,
  type ChatsLeft,
  type Choice,
  type Chosen,
  type Customer,
  getChatsLeft,
  getChoices,
  getCustomers,
  getSession,
  startSession,
} from "@/lib/api";
import { defaults, NewCustomer } from "./new-customer";
import { CardBox, Messages, Progress, SlowNotice, useNews } from "./parts";

const MAX_LENGTH = 2000;
const HIDDEN_CHECKS = 40; // in a hidden tab: 10 minutes
const OWN = "own"; // the list entry "New customer"
const MINUTE_MS = 60_000;

// Each button sends a normal message, so it takes the same way as typing.
const QUICK = [
  { label: "Refund a fee", text: "I want a fee refund" },
  { label: "Get a new card", text: "I need a new card" },
  { label: "Raise my limit", text: "I want a higher credit limit" },
];

// The server decides what is shown: messages, buttons, the code box. This page only draws it.
export default function Chat() {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [customerId, setCustomerId] = useState<number | typeof OWN | null>(null);
  const [choices, setChoices] = useState<Choice[]>([]);
  const [chosen, setChosen] = useState<Chosen>({});
  const [session, setSession] = useState<ChatSession | null>(null);
  const [left, setLeft] = useState<ChatsLeft | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(true);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [error, setError] = useState<string | null>(null);
  // An action that got no answer. Doing the same again keeps its id, so the server can
  // tell that it is the same one and handles it only once.
  const failed = useRef<{ what: string; id: string } | null>(null);

  // Fill the dropdown on first load, and again when "Try again" is pressed.
  useEffect(() => {
    let ignore = false; // set when the page goes away before the answer arrives
    Promise.all([getCustomers(), getChoices()])
      .then(([list, form]) => {
        if (ignore) return;
        setChoices(form);
        setChosen(defaults(form));
        setCustomers(list);
        setCustomerId(list[0]?.id ?? null);
        if (list.length === 0) setError("There are no demo customers yet.");
      })
      .catch((e: Error) => {
        if (!ignore) setError(e.message);
      })
      .finally(() => {
        if (!ignore) setBusy(false);
      });
    return () => {
      ignore = true;
    };
  }, [loadAttempt]);

  // New chats left: ask at the start, when the visitor comes back, and every minute at 0.
  const none = left?.left === 0;
  useEffect(() => {
    let ignore = false;
    const ask = () =>
      void getChatsLeft().then((now) => {
        if (!ignore) setLeft(now);
      });
    const back = () => {
      if (document.visibilityState === "visible") ask();
    };
    ask();
    document.addEventListener("visibilitychange", back);
    const timer = none ? setInterval(ask, MINUTE_MS) : undefined;
    return () => {
      ignore = true;
      document.removeEventListener("visibilitychange", back);
      clearInterval(timer);
    };
  }, [none]);

  // While a person has to decide, look for news. More often while they are in the chat.
  const sessionId = session?.session_id;
  const isWaiting = (session?.waiting_for_person.length ?? 0) > 0;
  const personHere = session?.person_here === true;
  const look = () => {
    if (!sessionId) return;
    getSession(sessionId)
      .then((news) => setSession((now) => newer(now, news)))
      .catch(() => {}); // the next check may work
  };
  useNews(sessionId && (isWaiting || personHere) ? look : null, personHere, HIDDEN_CHECKS);

  async function start() {
    if (customerId === null) return;
    setBusy(true);
    setError(null);
    try {
      const who = customerId === OWN ? { custom: chosen } : { customer_id: customerId };
      setSession(await startSession(who));
      setText("");
      failed.current = null;
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      void getChatsLeft().then(setLeft);
    }
  }

  async function send(what: Act) {
    if (!session || busy) return;
    const key = JSON.stringify(what);
    const id = failed.current?.what === key ? failed.current.id : crypto.randomUUID();
    failed.current = null;
    setBusy(true);
    setError(null);
    try {
      const news = await act(session.session_id, id, what);
      setSession((now) => newer(now, news)); // a check may have been faster
      if ("text" in what) setText("");
    } catch (e) {
      setError((e as Error).message);
      if (e instanceof ApiError && e.status === 409) {
        // The page was behind. Show how things are now.
        getSession(session.session_id).then(setSession, () => {});
      } else {
        failed.current = { what: key, id };
      }
    } finally {
      setBusy(false);
    }
  }

  const problem = error && (
    <p className="error" role="alert">
      {error}
    </p>
  );

  if (!session) {
    return (
      <section className="box narrow" aria-label="Start">
        <h2>Ask your card company</h2>
        <p className="notice">
          Refund a fee, get a new card or ask for a higher limit. You can also ask about the rules. All customers are invented.
          Please don&apos;t enter personal data.
        </p>
        <label htmlFor="customer">Choose an invented customer</label>
        <select
          id="customer"
          value={customerId ?? ""}
          disabled={customers.length === 0 || busy}
          onChange={(e) => setCustomerId(e.target.value === OWN ? OWN : Number(e.target.value))}
        >
          {customers.length === 0 && (
            <option value="">{busy ? "Loading customers…" : "No customers"}</option>
          )}
          {choices.length > 0 && <option value={OWN}>New customer (build your own)</option>}
          {customers.map((c) => (
            <option key={c.id} value={c.id}>
              {c.label}
            </option>
          ))}
        </select>
        {customerId === OWN && (
          <NewCustomer choices={choices} chosen={chosen} onChange={setChosen} />
        )}
        <p className="buttons">
          <button
            type="button"
            disabled={customerId === null || busy || none}
            onClick={() => void start()}
          >
            Start chat
          </button>
          {!busy && customers.length === 0 && (
            <button
              type="button"
              onClick={() => {
                setError(null);
                setBusy(true);
                setLoadAttempt((n) => n + 1);
              }}
            >
              Try again
            </button>
          )}
        </p>
        <NewChats left={left} />
        {busy && <SlowNotice />}
        {problem}
      </section>
    );
  }

  const prompt = session.prompt;
  const trimmed = text.trim();
  return (
    <div className="chat">
      <div>
        <CardBox customer={session.customer} card={session.card} />
        <p className="buttons">
          <button
            type="button"
            className="quiet"
            disabled={busy || none}
            onClick={() => void start()}
          >
            Start again
          </button>
          <button
            type="button"
            className="quiet"
            disabled={busy || none}
            onClick={() => {
              setSession(null);
              setError(null);
            }}
          >
            Other customer
          </button>
        </p>
        <NewChats left={left} open />
      </div>
      <section className="box" aria-label="Chat">
        {session.progress && session.progress.length > 0 && <Progress steps={session.progress} />}
        <Messages messages={session.messages} steady={personHere} />

        {(session.messages.length === 0 || prompt?.kind === "answered") && (
          <p className="buttons">
            {QUICK.map((q) => (
              <button
                key={q.label}
                type="button"
                className="quiet"
                disabled={busy}
                onClick={() => void send({ text: q.text })}
              >
                {q.label}
              </button>
            ))}
          </p>
        )}

        {session.ending && (
          <p className={session.ending.text === "done" ? "ending good" : "ending"}>
            <strong>{session.ending.title}:</strong> {session.ending.text}
          </p>
        )}
        {personHere && (
          <p className="here" role="status">
            You are writing with a person from our team. They decide about:{" "}
            {session.waiting_for_person.join(", ")}.
          </p>
        )}
        {!personHere && session.waiting_for_person.length > 0 && (
          <p className="waiting" role="status">
            Waiting for a person: {session.waiting_for_person.join(", ")}. The answer will appear
            here.
          </p>
        )}

        {session.extra && (
          <section className="extra" aria-label="Question for the person who decides">
            <h3>
              {session.extra.question}{" "}
              <span className="count">
                Question {session.extra.number} of {session.extra.of}
              </span>
            </h3>
            <p className="buttons">
              {session.extra.buttons.map((b) => (
                <button
                  key={b.value}
                  type="button"
                  className="quiet"
                  disabled={busy}
                  onClick={(e) => {
                    if (e.detail > 1) return; // a double-click must not answer the next question
                    void send({ button: { action: b.action, value: b.value } });
                  }}
                >
                  {b.label}
                </button>
              ))}
            </p>
            <p className="count">
              Your request is already waiting for a person. You can also answer in your own words.
            </p>
          </section>
        )}
        {prompt?.kind === "otp" && (
          // The key gives every request its own empty box.
          <CodeBox
            key={session.messages.length}
            sms={prompt.demo_sms}
            busy={busy}
            onSend={(code) => void send({ button: { action: "code", value: code } })}
          />
        )}
        {prompt && prompt.buttons.length > 0 && (
          <p className="buttons">
            {prompt.buttons.map((b) => (
              <button
                key={b.action + b.value}
                type="button"
                className={
                  b.value === "no" || ["no", "person"].includes(b.action) ? "quiet" : undefined
                }
                disabled={busy}
                onClick={(e) => {
                  // The second half of a double-click must not answer the next question.
                  if (e.detail > 1) return;
                  void send({ button: { action: b.action, value: b.value } });
                }}
              >
                {b.label}
              </button>
            ))}
          </p>
        )}

        {busy && <SlowNotice />}
        {problem}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (trimmed) void send({ text: trimmed });
          }}
        >
          <label htmlFor="text">Message</label>
          <p className="count" id="notice">
            Demo: please don&apos;t type real names, card numbers or other personal details.
            {session.reader_on && " New requests and questions are read by an AI service (Groq)."}
          </p>
          <textarea
            id="text"
            aria-describedby="notice"
            rows={3}
            maxLength={MAX_LENGTH}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              // Enter sends, Shift+Enter makes a new line.
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                if (trimmed) void send({ text: trimmed });
              }
            }}
          />
          <div className="row">
            <span className="count">
              {text.length} / {MAX_LENGTH}
            </span>
            <button type="submit" disabled={trimmed === "" || busy}>
              Send
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

function NewChats({ left, open }: { left: ChatsLeft | null; open?: boolean }) {
  if (!left) return null;
  let text = `${left.left} of ${left.of} new chats left this hour.`;
  if (left.left === 0 && left.minutes === null) {
    text = "No new chats left. The demo is full for today. Please try again later.";
  } else if (left.left === 0) {
    const minutes = left.minutes === 1 ? "1 minute" : `${left.minutes} minutes`;
    text = `No new chats left. The next one is free in ${minutes}.`;
  }
  return (
    <p className="count">
      {text}
      {left.left === 0 && open && " You can go on with this chat."}
      <small>Counted for your internet connection</small>
    </p>
  );
}

// A slow check must not replace what the customer has done in the meantime.
function newer(now: ChatSession | null, news: ChatSession): ChatSession | null {
  if (now?.session_id !== news.session_id) return now;
  return news.messages.length >= now.messages.length ? news : now;
}

function CodeBox(props: { sms: string | null; busy: boolean; onSend: (code: string) => void }) {
  const [code, setCode] = useState("");
  return (
    <form
      className="code"
      onSubmit={(e) => {
        e.preventDefault();
        if (code.length === 6) props.onSend(code);
      }}
    >
      <p className="sms">
        <span className="who">Demo SMS</span>
        {props.sms ? (
          <>
            Your code is <strong>{props.sms}</strong>. It works for 5 minutes.
          </>
        ) : (
          "This code is too old."
        )}
      </p>
      <label htmlFor="code">Code</label>
      <div className="row">
        <input
          id="code"
          inputMode="numeric"
          autoComplete="off"
          maxLength={6}
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
        />
        <button type="submit" disabled={code.length !== 6 || props.busy}>
          Send code
        </button>
      </div>
    </form>
  );
}
