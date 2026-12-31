// Calls to the backend. Every failure becomes an ApiError whose message is
// plain words, safe to show on the page.

const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");

// The free host can take about a minute to wake up, so wait longer than that.
const TIMEOUT_MS = 90_000;

const UNAVAILABLE = "The service is unavailable right now. Please try again.";

export type Customer = { id: number; label: string };
export type Choice = {
  name: string;
  label: string;
  needs_fee: boolean;
  options: { value: string | number; label: string }[];
};
export type Chosen = Record<string, string | number | null>;
/** One section of the Nirnay policy or of the RBI rules, word for word. */
export type Passage = { document: string; place: string; title: string; text: string };
export type Message = {
  id: number;
  role: "customer" | "assistant";
  text: string;
  /** Only for an answer from the documents. by_model: a language model wrote the sentences. */
  info?: { by_model: boolean; passages: Passage[] } | null;
};
export type Button = { action: string; value: string; label: string };
export type Card = {
  status: string;
  credit_limit: number;
  fees: { label: string; refunded: boolean }[];
};

export type ChatSession = {
  session_id: string;
  customer: string;
  card: Card;
  messages: Message[];
  prompt: { kind: string; buttons: Button[]; demo_sms: string | null } | null;
  waiting_for_person: string[];
  // Newer: a backend that was deployed earlier does not send these.
  progress?: Step[];
  ending?: { title: string; text: string } | null;
  /** A person has taken over the chat, and Nirnay is silent. */
  person_here?: boolean;
  /** A question for the person who decides. The request is in the queue already. */
  extra?: { question: string; number: number; of: number; buttons: Button[] } | null;
  reader_on?: boolean; // new requests are read by a language model
};
export type Step = { label: string; state: "done" | "now" | "todo" | "missed" | "ended" };

/** minutes: until the next new chat is free. left 0 without minutes: full for today. */
export type ChatsLeft = { left: number; of: number; minutes: number | null };

export type QueueItem = {
  id: number;
  title: string;
  why: string;
  band: string | null;
  created_at: string;
  waiting_since?: string;
  person_here?: boolean;
  customer?: string;
};

/** Activity on the demo site, not test results. */
export type Stats = {
  waiting: number;
  oldest_waiting_since: string | null;
  decided_by_person: number;
  without_person: number; // of "handled"
  handled: number;
};

export type Fact = { label: string; value: string; share?: number | null };
export type Check = {
  state: "ok" | "person" | "against" | "unknown";
  text: string;
  rules?: Passage[];
};

/** What the customer says about a question. Nobody has checked it. */
export type Said = {
  question: string;
  answer: string | null;
  state: "answered" | "own_words" | "skipped" | "open" | "none";
};

// The fields with a question mark are newer: a backend that was deployed earlier does not send them.
export type ReviewDetail = {
  id: number;
  title: string;
  why: string;
  customer: string;
  card: Card;
  address_changed_on: string | null;
  replaced_on: string[];
  messages: Message[];
  action: string | null;
  obstacle: string | null;
  buttons: ("approve" | "decline" | "close")[];
  is_limit_increase: boolean;
  risk: { band: string; raises: string[]; lowers: string[]; note: string | null } | null;
  support_line: string | null;
  limit_change?: { text: string; times: string } | null;
  summary?: Fact[];
  checks?: Check[];
  to_check?: string[];
  says?: Said[];
  person_here?: boolean;
  /** What the reviewer can fill in: one of the options, or a limit between two numbers. */
  missing?: {
    name: string;
    question: string;
    options: { value: string; label: string }[];
    above: number | null;
    at_most: number | null;
  } | null;
  history?: { id: number; title: string; outcome: string; created_at: string }[];
  decline_reasons?: { key: string; message: string }[];
  outcome: string | null;
  audit: {
    created_at: string;
    actor: string;
    reason: string;
    next_step: string;
    outcome: string | null;
    tier: number;
    trust_reason: string | null;
    note: string | null;
  }[];
};

export class ApiError extends Error {
  constructor(
    message: string,
    public status = 0, // 0: no answer from the server
  ) {
    super(message);
  }
}

const MESSAGES: Record<number, string> = {
  401: "Please sign in again.",
  404: "This was not found. Please start again.",
  409: "That is not possible any more.",
  422: "That can't be sent. Use between 1 and 2000 characters.",
  429: "Too many requests. Please wait a little and try again.",
};

async function request<T>(path: string, body?: unknown, token?: string): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers["Authorization"] = `Bearer ${token}`;
  let response: Response;
  try {
    response = await fetch(API_URL + path, {
      method: body === undefined ? "GET" : "POST",
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    // Server unreachable, blocked by the browser, or timed out.
    throw new ApiError(UNAVAILABLE);
  }
  if (!response.ok) {
    throw new ApiError(MESSAGES[response.status] ?? UNAVAILABLE, response.status);
  }
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError(UNAVAILABLE);
  }
}

// ---------- chat ----------

export const getCustomers = () => request<Customer[]>("/customers");

/** The form for an own customer. An older backend does not have it: then the list is empty. */
export const getChoices = () => request<Choice[]>("/custom-choices").catch((): Choice[] => []);

/** New chats for this visitor. null: not known, then the page says nothing about it. */
export const getChatsLeft = () =>
  request<ChatsLeft>("/chats-left").catch((): ChatsLeft | null => null);

/** One of the demo customers, or an own one. */
export type Who = { customer_id: number } | { custom: Chosen };

export const startSession = (who: Who) => request<ChatSession>("/sessions", who);

export const getSession = (sessionId: string) => request<ChatSession>(`/sessions/${sessionId}`);

/** What the customer does: writes a text or presses a button. */
export type Act = { text: string } | { button: { action: string; value: string } };

export const act = (sessionId: string, clientId: string, what: Act) =>
  request<ChatSession>("/chat", { session_id: sessionId, client_id: clientId, ...what });

// ---------- reviewer ----------

export async function login(password: string): Promise<string> {
  try {
    return (await request<{ token: string }>("/review/login", { password })).token;
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) throw new ApiError("Wrong password.", 401);
    if (e instanceof ApiError && e.status === 503) {
      throw new ApiError("The reviewer page is switched off, or the service is down.", 503);
    }
    throw e;
  }
}

export const getQueue = (token: string) => request<QueueItem[]>("/review/queue", undefined, token);

/** null: an older backend, or no answer. Then the page leaves the counters out. */
export const getStats = (token: string) =>
  request<Stats>("/review/stats", undefined, token).catch((): Stats | null => null);

export const getRequest = (token: string, id: number) =>
  request<ReviewDetail>(`/review/requests/${id}`, undefined, token);

/** The three best passages. Only the typed question is sent. */
export const searchRules = (token: string, question: string) =>
  request<{ is_found: boolean; passages: Passage[]; can_write?: boolean }>(
    "/review/rules",
    { question },
    token,
  );

/** A short text by a language model. text null: there is no usable answer. */
export const shortAnswer = (token: string, question: string) =>
  request<{ text: string | null }>("/review/rules/answer", { question }, token);

/** Sets something that is missing. This decides nothing. */
export const fillIn = (token: string, id: number, name: string, value: string) =>
  request<ReviewDetail>(`/review/requests/${id}/details`, { name, value }, token);

/** Takes over the chat of this request, or gives it back to Nirnay. */
export const changeChat = (token: string, id: number, action: "take_over" | "give_back") =>
  request<ReviewDetail>(`/review/requests/${id}/chat`, { action }, token);

/** The customer reads this. client_id: the same message again is saved only once. */
export const writeToCustomer = (token: string, id: number, client_id: string, text: string) =>
  request<ReviewDetail>(`/review/requests/${id}/messages`, { client_id, text }, token);

/** What the reviewer decides. The note stays private, the reason to decline is for the customer. */
export type Verdict = { action: string; note: string; decline_reason?: string };

export const review = (token: string, id: number, verdict: Verdict) =>
  request<ReviewDetail>(`/review/requests/${id}`, verdict, token);
