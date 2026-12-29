"use client";

// Small pieces that the chat page and the reviewer page share.

import { useEffect, useRef, useState } from "react";
import type { Card, Message, Step } from "@/lib/api";

const SLOW_AFTER_MS = 3000;

export function Header({ page }: { page?: string }) {
  return (
    <header className="top">
      <div>
        <h1>
          <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" fill="none">
            <rect x="2" y="5" width="20" height="14" rx="3" stroke="currentColor" strokeWidth="2" />
            <path d="M7 12.5l3 3 6-6.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </svg>
          Nirnay
        </h1>
        {page && <span>{page}</span>}
        <span className="tag">Demo, no real card or money</span>
      </div>
    </header>
  );
}

export function Messages({ messages }: { messages: Message[] }) {
  // Keep the newest message in view once the list is long enough to scroll.
  const listRef = useRef<HTMLUListElement>(null);
  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [messages]);

  return (
    <ul ref={listRef} className="messages" aria-live="polite" aria-label="Messages">
      {messages.length === 0 && <li className="empty">No messages yet.</li>}
      {messages.map((m) => (
        <li key={m.id} className={m.role}>
          <span className="who">{m.role === "customer" ? "Customer" : "Nirnay"}</span>
          {m.text}
        </li>
      ))}
    </ul>
  );
}

const STEP_SIGNS = {
  done: { sign: "✓", words: "done" },
  now: { sign: "●", words: "now" },
  todo: { sign: "○", words: "not yet" },
  missed: { sign: "–", words: "not finished" },
  ended: { sign: "■", words: "the end" },
};

/** How far the newest request is. The server sends the steps. */
export function Progress({ steps }: { steps: Step[] }) {
  return (
    <ol className="progress" aria-label="Progress of your request">
      {steps.map((s) => (
        <li key={s.label} className={s.state} aria-current={s.state === "now" ? "step" : undefined}>
          <span aria-hidden="true">{STEP_SIGNS[s.state].sign}</span> {s.label}
          <span className="unseen"> ({STEP_SIGNS[s.state].words})</span>
        </li>
      ))}
    </ol>
  );
}

/** The card beside the chat. On a phone only the fees are folded away. */
export function CardBox({ customer, card }: { customer: string; card: Card }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="box card" aria-label="Your card">
      <h2>{customer}</h2>
      <div className="plastic">
        <span>
          <span className="who">Card</span>
          {card.status}
        </span>
        <span>
          <span className="who">Credit limit</span>
          <strong>{card.credit_limit.toLocaleString("en-IN")} rupees</strong>
        </span>
      </div>
      <button
        type="button"
        className="quiet fold"
        aria-expanded={open}
        aria-controls="fees"
        onClick={() => setOpen(!open)}
      >
        {open ? "Hide fees" : `Show fees (${card.fees.length})`}
      </button>
      <div id="fees" className={open ? undefined : "folded"}>
        <h3>Fees</h3>
        {card.fees.length === 0 && <p className="notice">No fees on this card.</p>}
        <ul className="fees">
          {card.fees.map((fee, i) => (
            <li key={i}>
              {fee.label}
              {fee.refunded && (
                <>
                  {" "}
                  <span className="tag good">(refunded)</span>
                </>
              )}
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

export function CardFacts({ card }: { card: Card }) {
  return (
    <dl className="facts">
      <dt>Card</dt>
      <dd>{card.status}</dd>
      <dt>Credit limit</dt>
      <dd>{card.credit_limit.toLocaleString("en-IN")} rupees</dd>
      <dt>Fees</dt>
      <dd>
        {card.fees.length === 0 && "none"}
        {card.fees.map((fee, i) => (
          <div key={i}>
            {fee.label}
            {fee.refunded && " (refunded)"}
          </div>
        ))}
      </dd>
    </dl>
  );
}

// Shown while a request runs, but only says something after three seconds.
export function SlowNotice() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);
  return slow ? (
    <p className="slow" role="status">
      Waking the server, this can take up to a minute
    </p>
  ) : null;
}
