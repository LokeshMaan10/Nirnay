import Chat from "./chat";
import { Header } from "./parts";

export default function Home() {
  return (
    <>
      <Header />
      <main>
        <Chat />
      </main>
    </>
  );
}
