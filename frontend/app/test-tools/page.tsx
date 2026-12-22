"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface ProviderOption {
  id: number;
  name: string;
}

export default function TestToolsPage() {
  const [token, setToken] = useState("");
  const [providers, setProviders] = useState<ProviderOption[]>([]);
  const [providerId, setProviderId] = useState(1);
  const [result, setResult] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setToken(sessionStorage.getItem("prowider-test-token") || "");
    apiFetch<ProviderOption[]>("/api/providers").then(setProviders).catch(() => {});
  }, []);

  async function run(label: string, action: () => Promise<unknown>) {
    setBusy(true);
    sessionStorage.setItem("prowider-test-token", token);
    try {
      const data = await action();
      setResult(`${label}\n${JSON.stringify(data, null, 2)}`);
    } catch (e) {
      setResult(`${label} FAILED\n${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  }

  const headers = { "X-Test-Token": token };
  const post = (path: string, body?: unknown) =>
    apiFetch(path, {
      method: "POST",
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  const get = (path: string) => apiFetch(path, { headers });

  return (
    <>
      <h1>Test Tools</h1>
      <p className="muted">
        Protected evaluation panel. Enter the test-tools token (the
        TEST_TOOLS_TOKEN configured on the backend) to run simulations
        without Postman or code. Ordinary visitors without the token cannot
        activate subscriptions or generate leads.
      </p>

      <div className="card">
        <label htmlFor="token">Test-tools token</label>
        <input id="token" type="password" value={token}
          placeholder="Enter TEST_TOOLS_TOKEN"
          onChange={(e) => setToken(e.target.value)} />

        <h2 style={{ marginTop: 24 }}>Lead generation</h2>
        <div className="btn-row">
          <button className="btn" disabled={busy}
            onClick={() => run("Generate 1 test lead", () =>
              post("/api/test-tools/generate-leads", { count: 1 }))}>
            Generate 1 Lead
          </button>
          <button className="btn" disabled={busy}
            onClick={() => run("Generate 10 simultaneous leads", () =>
              post("/api/test-tools/generate-leads", { count: 10 }))}>
            Generate 10 Simultaneously
          </button>
          <button className="btn" disabled={busy}
            onClick={() => run("Generate 20 simultaneous leads", () =>
              post("/api/test-tools/generate-leads", { count: 20 }))}>
            Generate 20 Simultaneously
          </button>
        </div>

        <h2>Subscription &amp; payment webhook</h2>
        <label htmlFor="provider">Provider</label>
        <select id="provider" value={providerId}
          onChange={(e) => setProviderId(Number(e.target.value))}>
          {providers.map((p) => (
            <option key={p.id} value={p.id}>{p.name}</option>
          ))}
        </select>
        <div className="btn-row">
          <button className="btn" disabled={busy}
            onClick={() => run("Simulate successful payment", () =>
              post("/api/test-tools/simulate-payment",
                { provider_id: providerId, outcome: "success" }))}>
            Simulate Payment Success
          </button>
          <button className="btn secondary" disabled={busy}
            onClick={() => run("Simulate failed payment", () =>
              post("/api/test-tools/simulate-payment",
                { provider_id: providerId, outcome: "failed" }))}>
            Simulate Payment Failure
          </button>
          <button className="btn secondary" disabled={busy}
            onClick={() => run("Duplicate webhook (same event twice)", () =>
              post("/api/test-tools/simulate-payment",
                { provider_id: providerId, outcome: "success", duplicate: true }))}>
            Trigger Duplicate Webhook
          </button>
          <button className="btn secondary" disabled={busy}
            onClick={() => run("Invalid webhook signature", () =>
              post("/api/test-tools/simulate-payment",
                { provider_id: providerId, outcome: "success", invalid_signature: true }))}>
            Test Invalid Signature
          </button>
        </div>

        <h2>Inspect &amp; recover</h2>
        <div className="btn-row">
          <button className="btn secondary" disabled={busy}
            onClick={() => run("Provider quotas", () => get("/api/test-tools/quotas"))}>
            View Provider Quotas
          </button>
          <button className="btn secondary" disabled={busy}
            onClick={() => run("Pending allocations", () => get("/api/test-tools/pending"))}>
            View Pending Allocations
          </button>
          <button className="btn secondary" disabled={busy}
            onClick={() => run("Retry pending allocations + failed notifications",
              () => post("/api/test-tools/retry"))}>
            Retry Failed Allocations / Notifications
          </button>
          <button className="btn secondary" disabled={busy}
            onClick={() => run("Payment & webhook history",
              () => get("/api/test-tools/payment-history"))}>
            View Payment History
          </button>
          <button className="btn secondary" disabled={busy}
            onClick={() => {
              if (window.confirm("Reset all demo leads, payments and quotas?")) {
                run("Reset demo data", () => post("/api/test-tools/reset"));
              }
            }}>
            Reset Demo Data
          </button>
        </div>
      </div>

      {result && <pre className="result">{result}</pre>}
    </>
  );
}
