import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Prowider — Lead Generation & Automatic Distribution",
  description:
    "Customer enquiries automatically distributed to exactly three eligible service providers, fairly and reliably.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="topbar">
          <Link href="/" className="brand">Prowider</Link>
          <nav>
            <Link href="/request-service">Request Service</Link>
            <Link href="/dashboard">Provider Dashboard</Link>
            <Link href="/test-tools">Test Tools</Link>
          </nav>
        </header>
        <main className="container">{children}</main>
        <footer className="footer">
          Prowider mini lead-distribution system — Next.js frontend, Python
          (FastAPI) backend, PostgreSQL database.
        </footer>
      </body>
    </html>
  );
}
