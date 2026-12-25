import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Nirnay demo",
  description: "Demo chat page for Nirnay, a servicing agent for a fictional card company.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
