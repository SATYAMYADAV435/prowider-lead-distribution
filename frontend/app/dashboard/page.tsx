"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch, ProviderDashboard, Service } from "@/lib/api";

export default function DashboardPage() {
  const [providers, setProviders] = useState<ProviderDashboard[]>([]);
  const [services, setServices] = useState<Service[]>([]);
  const [search, setSearch] = useState("");
  const [serviceId, setServiceId] = useState("");
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState<string>("");

  const load = useCallback(async () => {
    const params = new URLSearchParams({
      page: String(page),
      page_size: "5",
    });
    if (search.trim()) params.set("search", search.trim());
    if (serviceId) params.set("service_id", serviceId);
    try {
      const data = await apiFetch<{ providers: ProviderDashboard[] }>(
        `/api/dashboard?${params.toString()}`,
      );
      setProviders(data.providers);
      setError("");
      setLastUpdated(new Date().toLocaleTimeString());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load dashboard");
    }
  }, [page, search, serviceId]);

  useEffect(() => {
    apiFetch<Service[]>("/api/services").then(setServices).catch(() => {});
  }, []);

  // Automatic updates: poll every 3 seconds so new leads, counts and
  // remaining quota appear without a browser refresh.
  useEffect(() => {
    load();
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, [load]);

  const totalPages = Math.max(1, ...providers.map((p) => p.total_pages || 1));

  return (
    <>
      <h1>Provider Dashboard</h1>
      <p className="muted">
        All eight providers in one common testing dashboard. Updates
        automatically every 3 seconds
        {lastUpdated ? ` — last updated ${lastUpdated}` : ""}. Open this page
        in one tab and submit an enquiry in another: the lead appears here
        without refreshing.
      </p>

      <div className="toolbar">
        <div>
          <label htmlFor="search">Search leads</label>
          <input id="search" placeholder="Name, mobile, city or description"
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
        </div>
        <div>
          <label htmlFor="service-filter">Filter by service</label>
          <select id="service-filter" value={serviceId}
            onChange={(e) => { setServiceId(e.target.value); setPage(1); }}>
            <option value="">All services</option>
            {services.map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        </div>
        <div className="btn-row">
          <button className="btn secondary" disabled={page <= 1}
            onClick={() => setPage(page - 1)}>← Prev</button>
          <span className="muted">Page {page} of {totalPages}</span>
          <button className="btn secondary" disabled={page >= totalPages}
            onClick={() => setPage(page + 1)}>Next →</button>
        </div>
      </div>

      {error && <div className="notice error">{error}</div>}

      <section className="grid">
        {providers.map((provider) => (
          <article className="card" key={provider.id}>
            <h2>{provider.name}</h2>
            <div>
              {provider.services.map((s) => (
                <span className="badge" key={s}>{s}</span>
              ))}
              <span className={`badge ${provider.is_active ? "green" : "yellow"}`}>
                {provider.is_active ? "Active" : "Inactive"}
              </span>
              <span className="badge grey">{provider.subscription_status}</span>
            </div>
            <div className="stats">
              <span>Quota <strong>{provider.monthly_quota}</strong></span>
              <span>Received <strong>{provider.total_leads_received}</strong></span>
              <span>Remaining <strong>{provider.remaining_quota}</strong></span>
            </div>
            <div className="quota-bar" aria-label="Quota used">
              <div className="quota-fill"
                style={{ width: `${(provider.quota_used / provider.monthly_quota) * 100}%` }} />
            </div>

            <h3 style={{ marginTop: 18 }}>
              Leads ({provider.leads_total})
            </h3>
            {provider.leads.length === 0 && (
              <p className="muted">No leads match.</p>
            )}
            {provider.leads.map((lead) => (
              <div className="lead" key={lead.id}>
                <strong>{lead.customer_name}</strong>{" "}
                <span className="badge">{lead.service_name}</span>
                <div>{lead.description}</div>
                <div className="meta">
                  {lead.mobile_number} · {lead.city} ·{" "}
                  {lead.created_at
                    ? new Date(lead.created_at).toLocaleString()
                    : ""}
                </div>
              </div>
            ))}
          </article>
        ))}
      </section>
    </>
  );
}
