// Calls to the backend. Every failure becomes an ApiError whose message is
// plain words, safe to show on the page.

const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");

// The free host can take about a minute to wake up, so wait longer than that.
const TIMEOUT_MS = 90_000;

const UNAVAILABLE = "The service is unavailable right now. Please try again.";

export type Customer = { id: number; label: string };

export type ChatReply = {
  conversation_id: string;
  message_id: number;
  reply: string;
  created_at: string;
};

export class ApiError extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(API_URL + path, { ...init, signal: AbortSignal.timeout(TIMEOUT_MS) });
  } catch {
    // Server unreachable, blocked by the browser, or timed out.
    throw new ApiError(UNAVAILABLE);
  }
  if (response.status === 404) {
    throw new ApiError("This customer or conversation was not found. Please reload the page.");
  }
  if (response.status === 422) {
    throw new ApiError("That message can't be sent. Use between 1 and 2000 characters.");
  }
  if (!response.ok) {
    throw new ApiError(UNAVAILABLE);
  }
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError(UNAVAILABLE);
  }
}

export function getCustomers(): Promise<Customer[]> {
  return request<Customer[]>("/customers");
}

export function sendMessage(
  customerId: number,
  conversationId: string | null,
  text: string,
  clientId: string,
): Promise<ChatReply> {
  return request<ChatReply>("/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ customer_id: customerId, conversation_id: conversationId, text, client_id: clientId }),
  });
}
