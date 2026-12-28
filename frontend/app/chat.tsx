"use client";

import { useEffect, useRef, useState } from "react";
import { type Customer, getCustomers, sendMessage } from "@/lib/api";

const MAX_LENGTH = 2000;
const SLOW_AFTER_MS = 3000;

type Message = { id: number; role: "customer" | "assistant"; text: string };

export default function Chat() {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [customerId, setCustomerId] = useState<number | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [sending, setSending] = useState(false);
  // The id of a message that failed. Sending the same text again keeps the id, so the
  // server can tell that it is the same message and saves it only once.
  const failed = useRef<{ text: string; id: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Fill the dropdown on first load, and again when "Try again" is pressed.
  useEffect(() => {
    let ignore = false; // set when the page goes away before the answer arrives
    getCustomers()
      .then((list) => {
        if (ignore) return;
        setCustomers(list);
        setCustomerId(list[0]?.id ?? null);
        if (list.length === 0) setError("There are no demo customers yet.");
      })
      .catch((e: Error) => {
        if (!ignore) setError(e.message);
      })
      .finally(() => {
        if (!ignore) setLoading(false);
      });
    return () => {
      ignore = true;
    };
  }, [loadAttempt]);

  // Keep the newest message in view once the list is long enough to scroll.
  const listRef = useRef<HTMLUListElement>(null);
  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [messages]);

  function retryLoad() {
    setError(null);
    setLoading(true);
    setLoadAttempt((n) => n + 1);
  }

  function changeCustomer(id: number) {
    setCustomerId(id);
    setConversationId(null); // the next message starts a new conversation
    setMessages([]);
    setError(null);
  }

  const trimmed = text.trim();
  const canSend = customerId !== null && trimmed !== "" && !sending;

  async function send() {
    if (customerId === null || !canSend) return;
    const mine: Message = { id: Date.now(), role: "customer", text: trimmed };
    setMessages((list) => [...list, mine]);
    const clientId = failed.current?.text === trimmed ? failed.current.id : crypto.randomUUID();
    failed.current = null;
    setText("");
    setError(null);
    setSending(true);
    try {
      const answer = await sendMessage(customerId, conversationId, trimmed, clientId);
      setConversationId(answer.conversation_id);
      setMessages((list) => [
        ...list,
        { id: mine.id + 0.5, role: "assistant", text: answer.reply },
      ]);
    } catch (e) {
      // Take the message back out of the list and into the box, ready to resend.
      setMessages((list) => list.filter((m) => m.id !== mine.id));
      setText(trimmed);
      failed.current = { text: trimmed, id: clientId };
      setError((e as Error).message);
    } finally {
      setSending(false);
    }
  }

  return (
    <>
      <label htmlFor="customer">Customer</label>
      <select
        id="customer"
        value={customerId ?? ""}
        disabled={customers.length === 0 || sending}
        onChange={(e) => changeCustomer(Number(e.target.value))}
      >
        {customers.length === 0 && (
          <option value="">{loading ? "Loading customers…" : "No customers"}</option>
        )}
        {customers.map((c) => (
          <option key={c.id} value={c.id}>
            {c.label}
          </option>
        ))}
      </select>

      <ul ref={listRef} className="messages" aria-live="polite" aria-label="Messages">
        {messages.length === 0 && <li className="empty">No messages yet.</li>}
        {messages.map((m) => (
          <li key={m.id} className={m.role}>
            <span className="who">{m.role === "customer" ? "You" : "Nirnay"}</span>
            {m.text}
          </li>
        ))}
      </ul>

      {(loading || sending) && <SlowNotice />}
      {error && (
        <p className="error" role="alert">
          {error}{" "}
          {customers.length === 0 && (
            <button type="button" onClick={retryLoad}>
              Try again
            </button>
          )}
        </p>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <label htmlFor="text">Message</label>
        <textarea
          id="text"
          rows={3}
          maxLength={MAX_LENGTH}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            // Enter sends, Shift+Enter makes a new line.
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void send();
            }
          }}
        />
        <div className="row">
          <span className="count">
            {text.length} / {MAX_LENGTH}
          </span>
          <button type="submit" disabled={!canSend}>
            Send
          </button>
        </div>
      </form>
    </>
  );
}

// Shown while a request runs, but only says something after three seconds.
function SlowNotice() {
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
