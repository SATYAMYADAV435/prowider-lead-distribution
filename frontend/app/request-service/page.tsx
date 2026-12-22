"use client";

import { useEffect, useState } from "react";
import { apiFetch, Lead, Service } from "@/lib/api";

export default function RequestServicePage() {
  const [services, setServices] = useState<Service[]>([]);
  const [form, setForm] = useState({
    customer_name: "",
    mobile_number: "",
    city: "",
    service_id: 0,
    description: "",
  });
  const [result, setResult] = useState<Lead | null>(null);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    apiFetch<Service[]>("/api/services")
      .then((data) => {
        setServices(data);
        if (data.length) setForm((f) => ({ ...f, service_id: data[0].id }));
      })
      .catch((e) => setError(`Could not load services: ${e.message}`));
  }, []);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    setResult(null);
    try {
      const lead = await apiFetch<Lead>("/api/leads", {
        method: "POST",
        body: JSON.stringify(form),
      });
      setResult(lead);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Submission failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="card form-card">
      <h1>Request a Service</h1>
      <p className="muted">
        Submit your enquiry and it will be distributed automatically to three
        eligible providers. The same mobile number can enquire about
        different services, but not twice for the same service.
      </p>
      <form onSubmit={onSubmit}>
        <label htmlFor="name">Customer Name</label>
        <input id="name" required minLength={2} value={form.customer_name}
          onChange={(e) => setForm({ ...form, customer_name: e.target.value })} />

        <label htmlFor="mobile">Mobile Number</label>
        <input id="mobile" required inputMode="tel" placeholder="9999999999"
          value={form.mobile_number}
          onChange={(e) => setForm({ ...form, mobile_number: e.target.value })} />

        <label htmlFor="city">City</label>
        <input id="city" required minLength={2} value={form.city}
          onChange={(e) => setForm({ ...form, city: e.target.value })} />

        <label htmlFor="service">Service Type</label>
        <select id="service" required value={form.service_id}
          onChange={(e) => setForm({ ...form, service_id: Number(e.target.value) })}>
          {services.map((service) => (
            <option key={service.id} value={service.id}>{service.name}</option>
          ))}
        </select>

        <label htmlFor="description">Description of the Requirement</label>
        <textarea id="description" required minLength={5} value={form.description}
          onChange={(e) => setForm({ ...form, description: e.target.value })} />

        <div className="btn-row">
          <button className="btn" type="submit" disabled={submitting || !form.service_id}>
            {submitting ? "Submitting…" : "Submit Enquiry"}
          </button>
        </div>
      </form>

      {error && <div className="notice error">{error}</div>}
      {result && result.status === "allocated" && (
        <div className="notice success">
          <strong>Enquiry received and distributed.</strong>
          <br />
          Lead #{result.id} for {result.service_name} was assigned to:{" "}
          {result.assigned_providers.join(", ")}.
        </div>
      )}
      {result && result.status === "pending_allocation" && (
        <div className="notice warn">
          <strong>Enquiry received — pending allocation.</strong>
          <br />
          Lead #{result.id} could not be distributed yet: {result.pending_reason}
        </div>
      )}
    </div>
  );
}
