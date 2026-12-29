import type { Metadata } from "next";
import { Header } from "../parts";
import Reviewer from "./reviewer";

export const metadata: Metadata = { title: "Nirnay reviewer", robots: { index: false } };

export default function ReviewPage() {
  return (
    <>
      <Header page="Reviewer" />
      <main>
        <Reviewer />
      </main>
    </>
  );
}
