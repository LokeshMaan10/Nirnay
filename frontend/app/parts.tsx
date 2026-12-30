"use client";

// Small pieces that the chat page and the reviewer page share.

import { useEffect, useRef, useState } from "react";
import type { Card, Message, Passage, Step } from "@/lib/api";

const SLOW_AFTER_MS = 3000;
const FAST_MS = 4000;
const SLOW_MS = 15_000;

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

/**
 * Calls look() again and again: every 4 seconds if fast, else every 15, and at once when the
 * visitor comes back to the tab. In a hidden tab it is always 15 seconds, and hiddenLooks times.
 */
export function useNews(look: (() => void) | null, fast: boolean, hiddenLooks: number) {
  const newest = useRef(look);
  useEffect(() => {
    newest.current = look;
  });
  const isOn = look !== null;
  useEffect(() => {
    if (!isOn) return;
    let last = Date.now();
    let hidden = 0;
    const tick = () => {
      const visible = document.visibilityState === "visible";
      const wait = fast && visible ? FAST_MS : SLOW_MS;
      if (Date.now() - last < wait - 500) return; // timers are not exact
      if (visible) hidden = 0;
      else if (++hidden > hiddenLooks) return;
      last = Date.now();
      newest.current?.();
    };
    const timer = setInterval(tick, fast ? FAST_MS : SLOW_MS);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [isOn, fast, hiddenLooks]);
}

const WHO: Record<string, string> = {
  customer: "Customer",
  assistant: "Nirnay",
  person: "Person from our team",
};

/** steady: the list keeps its height, so that new messages don't move what is below. */
export function Messages({ messages, steady }: { messages: Message[]; steady?: boolean }) {
  // Keep the newest message in view, unless the reader has scrolled up to an older one.
  const listRef = useRef<HTMLUListElement>(null);
  const atEnd = useRef(true);
  useEffect(() => {
    const list = listRef.current;
    if (list && atEnd.current) list.scrollTop = list.scrollHeight;
  }, [messages.length, steady]);

  return (
    <ul
      ref={listRef}
      className={steady ? "messages steady" : "messages"}
      aria-live="polite"
      aria-label="Messages"
      onScroll={(e) => {
        const list = e.currentTarget;
        atEnd.current = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
      }}
    >
      {messages.length === 0 && <li className="empty">No messages yet.</li>}
      {messages.map((m) => (
        <li key={m.id} className={m.role}>
          <span className="who">{WHO[m.role] ?? "Nirnay"}</span>
          {m.text}
          {m.info && (
            <>
              <span className="count">
                {m.info.by_model && "Written by a language model from the rules below. "}
                For information only. Nothing was decided.
              </span>
              {/* Without the language model, the message is the rule itself. */}
              {m.info.by_model && <Rules passages={m.info.passages} />}
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

const DOCUMENTS: Record<string, string> = {
  nirnay: "Nirnay policy",
  rbi: "RBI rules for all banks",
};

/** Sections of the documents, word for word, always with the name of the document. */
export function Rules({ passages }: { passages: Passage[] }) {
  return (
    <div className="rules">
      {passages.map((p, i) => (
        <details key={i}>
          <summary>
            {DOCUMENTS[p.document] ?? p.document} {p.place}
          </summary>
          <blockquote>
            <span className="count">{p.title}</span>
            {p.text}
          </blockquote>
        </details>
      ))}
    </div>
  );
}

export function PassageText({ passage: p }: { passage: Passage }) {
  return (
    <blockquote>
      <strong>
        {DOCUMENTS[p.document] ?? p.document} {p.place}
      </strong>
      <span className="count">{p.title}</span>
      {p.text}
    </blockquote>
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
