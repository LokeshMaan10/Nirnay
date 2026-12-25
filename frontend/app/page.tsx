import Chat from "./chat";

export default function Home() {
  return (
    <main>
      <p className="notice">
        Demo. Placeholder customers. Nirnay cannot act on requests yet.
      </p>
      <h1>Nirnay</h1>
      <Chat />
    </main>
  );
}
