import type { Metadata } from "next";
import Reviewer from "./reviewer";

export const metadata: Metadata = { title: "Nirnay reviewer", robots: { index: false } };

export default function ReviewPage() {
  return (
    <main className="wide">
      <p className="notice">Demo with invented customers. No real card and no real money.</p>
      <h1>Nirnay reviewer</h1>
      <Reviewer />
    </main>
  );
}
