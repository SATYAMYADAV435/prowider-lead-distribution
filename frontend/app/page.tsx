import Link from "next/link";

export default function Home() {
  return (
    <>
      <section className="hero">
        <h1>Every enquiry, delivered to exactly three right providers.</h1>
        <p>
          Prowider collects customer service enquiries and automatically
          distributes each lead using mandatory-provider rules, fair
          rotation, and monthly quotas — reliably, even under simultaneous
          submissions.
        </p>
        <div className="btn-row">
          <Link className="btn" href="/request-service">Request a Service</Link>
          <Link className="btn secondary" href="/dashboard">View Provider Dashboard</Link>
        </div>
      </section>
      <section className="grid">
        <div className="card">
          <h3>Automatic distribution</h3>
          <p className="muted">
            Service 1 always goes to Provider 1 plus two rotating providers
            from 2–4. Service 2 always goes to Provider 5 plus two from 6–8.
            Service 3 always goes to Providers 1 and 4 plus one rotating
            provider. Exactly three, every time — or the lead is honestly
            marked pending with a reason.
          </p>
        </div>
        <div className="card">
          <h3>Reliable under load</h3>
          <p className="muted">
            PostgreSQL transactions, unique constraints and row locks stop
            duplicate enquiries, duplicate assignments and quota breaches
            when 20 leads arrive at the same moment.
          </p>
        </div>
        <div className="card">
          <h3>Live dashboard &amp; webhooks</h3>
          <p className="muted">
            Provider dashboards update automatically without refresh.
            Subscriptions activate only through a signed, idempotent payment
            webhook — duplicate or forged callbacks change nothing.
          </p>
        </div>
      </section>
    </>
  );
}
