export const API_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export interface Service {
  id: number;
  name: string;
}

export interface Lead {
  id: number;
  customer_name: string;
  mobile_number: string;
  city: string;
  service_id: number;
  service_name: string | null;
  description: string;
  status: string;
  pending_reason: string | null;
  assigned_providers: string[];
  created_at: string | null;
}

export interface ProviderDashboard {
  id: number;
  name: string;
  services: string[];
  monthly_quota: number;
  quota_used: number;
  remaining_quota: number;
  total_leads_received: number;
  is_active: boolean;
  subscription_status: string;
  leads: Lead[];
  leads_total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail =
      typeof data?.detail === "string"
        ? data.detail
        : JSON.stringify(data?.detail ?? data);
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return data as T;
}
