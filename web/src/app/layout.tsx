import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "GaadiDesk — Every service request has a next step", template: "%s | GaadiDesk" },
  description: "A workshop-ready service desk for dealership conversations, appointments and follow-up.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en-IN">
    <head><link rel="stylesheet" referrerPolicy="no-referrer"
      href="https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400;500;600;700&family=Noto+Sans+Devanagari:wght@400;500;600;700&display=swap" /></head>
    <body>{children}</body>
  </html>;
}
