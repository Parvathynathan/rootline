export type Severity = "info" | "warning" | "high" | "critical";
export type EventSeverity = "debug" | "info" | "warning" | "error" | "critical";
export type DeviceStatus = "online" | "degraded" | "offline" | "unknown";
export type Role = "viewer" | "operator" | "engineer" | "admin";

export interface Page<T> { items: T[]; total: number }
export interface Org { id: string; name: string; role: Role; is_demo: boolean; notify_min_severity: Severity; notify_muted: boolean }
export interface Me { id: string; name: string; email: string; organizations: Org[] }
export interface Meta { product: string; demo_mode: boolean; needs_setup: boolean }
export interface Site { id: string; name: string; location: string; timezone: string; devices: number }

export interface Metric { metric: string; label: string; unit: string; role?: string; source: Record<string, unknown> }
export interface DeviceRef { id: string; external_id: string; name: string; device_type: string; site: string; simulated: boolean }
export interface Device extends DeviceRef {
  status: DeviceStatus; status_reason: string; site_id: string; asset_group: string; criticality: string; monitoring_enabled: boolean;
  last_seen_at: string | null; suppressed_until: string | null; metrics: Metric[]; last_values: Record<string, { v: number; ts: number }>;
  integration: { id: string; name: string; connector_type: string; label: string; state: string };
}
export interface DeviceDetail extends Device {
  impact_note: string; meta: Record<string, string>; source_config: Record<string, unknown>; heartbeat_timeout_s: number; created_at: string;
  integration_detail: Integration; site_timezone: string; alerts: Alert[]; incidents: Incident[]; investigations: Investigation[];
}
export interface Capabilities { telemetry: boolean; events: boolean; logs: boolean; discovery: boolean; commands: boolean }
export interface Integration {
  id: string; name: string; connector_type: string; label: string; mode: string; capabilities: Capabilities; config: Record<string, unknown>;
  has_secrets: boolean; secrets_rotated_at: string | null; has_token: boolean; poll_interval_s: number; enabled: boolean; simulated: boolean; state: string;
  state_since: string | null; last_success_at: string | null; last_error: string | null; last_error_at: string | null;
  stats: { samples?: number; events?: number; rejected?: number; reconnects?: number; last_issue?: string; last_issue_at?: string }; created_at: string; devices?: number;
}
export interface IntegrationDetail extends Omit<Integration, "devices"> { devices: Device[]; log: EventRow[] }
export interface SchemaField { type?: string; title?: string; description?: string; default?: unknown }
export interface ConnectorInfo { type: string; label: string; description: string; mode: string; capabilities: Capabilities; schema: { properties: Record<string, SchemaField>; required?: string[] }; secret_fields: string[] }
export interface DiscoveredPoint { path: string; label: string; source: Record<string, unknown>; unit: string; value: number | null; group: string }

export interface IncidentLink { id: string; ref: string | null }
export interface EventRow { id: number; ts: string; received_at: string; severity: EventSeverity; event_type: string; code: string; message: string; correlation_id: string | null; device: DeviceRef | null; integration_id: string | null; incident: IncidentLink | null }
export interface EventDetail extends EventRow { raw: Record<string, unknown>; fingerprint: string; occurrences: number; first_seen: string; nearby: EventRow[] }
export interface Alert { id: string; rule_id: string | null; rule_name: string; kind: string; severity: Severity; state: string; summary: string; observed: Record<string, unknown>; occurrences: number; started_at: string; detected_at: string; last_at: string; cleared_at: string | null; device: DeviceRef | null; incident: IncidentLink | null }
export interface Rule { id: string; name: string; kind: string; kind_label: string; params: Record<string, unknown>; device_id: string | null; device: string | null; device_type: string | null; severity: Severity; opens_incident: boolean; incident_title: string; cooldown_s: number; enabled: boolean; muted_until: string | null }

export interface Incident {
  id: string; ref: string; title: string; kind: string; severity: Severity; status: "open" | "acknowledged" | "resolved"; verification: "suspected" | "verified" | "false_alarm";
  started_at: string; detected_at: string; last_activity_at: string; acknowledged_at: string | null; acknowledged_by: string | null; resolved_at: string | null;
  owner: { id: string; name: string } | null; resolution_note: string; confirmed_cause: string; escalation_level: number; device: DeviceRef;
}
export interface IncidentEvidence { id: string; kind: "event" | "alert" | "telemetry"; ref_id: string; ts: string; summary: string; snapshot: Record<string, unknown> }
export interface Activity { id: number; ts: string; kind: string; actor: string; text: string; ref: string | null }
export interface IncidentDetail extends Incident { impact_note: string; metrics: Metric[]; criticality: string; device_status: DeviceStatus; evidence: IncidentEvidence[]; activity: Activity[]; alerts: Alert[]; investigations: InvestigationDetail[]; reports: Report[]; deliveries: Delivery[] }

export interface Claim { statement: string; evidence: string[] }
export interface Cause { title: string; explanation: string; confidence: "low" | "medium" | "high"; supporting: Claim[]; contradicting: Claim[] }
export interface Findings { conclusion: "probable_cause" | "candidate_causes" | "insufficient_evidence"; summary: string; immediate_explanation: Claim | null; observed_facts: Claim[]; causes: Cause[]; unknowns: string[]; actions: { step: string; kind: "verify" | "corrective"; rationale: string }[]; removed: string[]; trigger_ts: string; trigger: string }
export interface Engine { provider?: string; model?: string | null; label?: string; seconds?: number; fallback_reason?: string; attempted?: string; attempts?: number }
export interface Investigation {
  id: string; ref: string; question: string; status: "queued" | "collecting" | "analyzing" | "reporting" | "completed" | "failed"; steps: { status: string; label: string; started_at: string; finished_at?: string }[];
  engine: Engine; error: string | null; requested_by: string; created_at: string; started_at: string | null; finished_at: string | null; not_before: string; window_start: string; window_end: string;
  device: DeviceRef; incident: IncidentLink | null; summary: string | null; conclusion: string | null; top_cause: string | null;
}
export interface EvidenceItem { key: string; kind: string; device_id: string | null; ref_id: string | null; ts: string | null; title: string; data: Record<string, unknown> }
export interface InvestigationDetail extends Investigation { findings?: Findings | null; evidence?: EvidenceItem[]; report?: { id: string; ref: string } | null; metrics?: Metric[] }

export interface Report { id: string; ref: string; title: string; created_at: string; generated_by: string; incident: IncidentLink; severity: Severity; device: { id: string; external_id: string; name: string; simulated: boolean; site: string }; current_status: string; summary: string | null; investigation_id: string | null }
export interface ReportContent {
  incident: { id: string; ref: string; title: string; severity: Severity; status: string; verification: string; started_at: string; detected_at: string; resolved_at: string | null; resolution_note: string; confirmed_cause: string; owner: string | null };
  device: { id: string; external_id: string; name: string; type: string; site: string; asset_group: string; criticality: string; simulated: boolean };
  impact: string; timeline: { ts: string; source: string; text: string }[];
  investigation: { id: string; ref: string; engine: Engine; window: [string, string]; findings: Findings } | null;
  manual?: (ManualQuote & { key: string })[]; // reports made before manuals existed do not have it
  evidence: { key: string; kind: string; ts: string | null; title: string; ref_id: string | null; device_id: string | null }[];
}
export interface ReportDetail extends Report { content: ReportContent; current_verification: string; deliveries: Delivery[] }
export interface Delivery { id: string; channel: string; target: string; status: "pending" | "retrying" | "delivered" | "failed"; attempts: number; detail: string; next_attempt_at: string | null; delivered_at: string | null; read_at: string | null; created_at: string; notification: { id: string; trigger: string; severity: Severity; title: string; body: string; link: string; incident_id: string | null; rule_name: string; created_at: string } }

/** What an alert of kind "forecast" observed. */
export interface Forecast { metric: string; label: string; unit: string; limit: number; op: ">" | "<"; level: number; level_ms: number; slope_per_min: number; eta_ms: number; first_eta_ms: number; trend_from_ms: number; outcome?: "reached" | "eased" | "stopped" | "not_watched" }
export interface Overview {
  generated_at: string; collector: { alive: boolean; beat_at: string | null };
  devices: Record<DeviceStatus | "total", number>; attention: Device[]; fleet: Device[];
  alerts: { active: number; by_severity: Record<Severity, number>; items: Alert[] };
  early_warnings: { items: Alert[]; past: { total: number; reached: number; eased: number; median_lead_s: number | null } };
  incidents: { open: number; unacknowledged: number; critical: number; items: Incident[]; recent: Incident[] };
  events_by_hour: { ts: string; warning: number; error: number; critical: number }[];
  investigations: Investigation[]; reports: Report[]; deliveries: Delivery[];
}
export interface ManualHit { manual_id: string; title: string; page: number; label: string; section: string; quote: string; words?: string[]; more: boolean }
export interface ManualQuote extends ManualHit { reasons: string[] }
export interface Manual { id: string; title: string; filename: string; size: number; pages: number; empty_pages: number; uploaded_by: string; created_at: string; devices: { id: string; external_id: string; name: string }[] }
export interface ManualDetail extends Manual { contents: { page: number; title: string }[] }
export interface MachineReading { metric: string; label: string; unit: string; value: number | null; unusual: "high" | "low" | null; usual: { low: number; high: number; mid: number } | null; limit: { value: number; op: ">" | "<"; used: number } | null }
export interface Machine { id: string; external_id: string; name: string; device_type: string; site: string; simulated: boolean; status: DeviceStatus; status_reason: string; stopped: boolean; alerts_paused: boolean; learning: boolean; score: number | null; band: "good" | "watch" | "act" | "unknown"; reasons: { points: number; text: string }[]; readings: MachineReading[] }
type InsightDevice = { id: string; external_id: string; name: string };
export interface Insights {
  generated_at: string; collector_alive: boolean; machines: Machine[]; summary: Record<Machine["band"], number> & { average: number | null };
  feed: { id: string; kind: string; severity: Severity; text: string; link: string; since: string | null; device: InsightDevice }[];
  recent: { ts: string; kind: "began" | "ended" | "note"; text: string; link: string; device: InsightDevice }[];
}
export interface Telemetry { start: number; end: number; step_ms: number; series: Record<string, [number, number, number, number][]> }
export interface OrgSettings {
  whatsapp_template: string;
  organization: { id: string; name: string; is_demo: boolean }; auto_investigate: boolean; auto_investigate_min_severity: Severity; service_remind_urgent_min: number; service_remind_normal_min: number; retention_telemetry_days: number; retention_events_days: number; retention_audit_days: number;
  ai: { provider: string; model: string; base_url: string; has_key: boolean; timeout_s: number; max_attempts: number; source: string }; email_available: boolean;
}
export interface NotificationRule { id: string; name: string; triggers: string[]; min_severity: Severity; site_id: string | null; device_id: string | null; incident_kind: string | null; roles: Role[]; channel_ids: string[]; escalate_after_min: number | null; escalate_roles: Role[]; escalate_channel_ids: string[]; enabled: boolean }
export interface Channel { id: string; name: string; kind: "webhook" | "email" | "whatsapp"; config: { url?: string; recipients?: string[]; phone_number_id?: string; template?: string; language?: string }; signed: boolean; enabled: boolean }
export type RequestStatus = "new" | "in_progress" | "waiting" | "solved" | "closed";
type Person = { id: string; name: string };
export interface ServiceRequest {
  id: string; ref: string; title: string; kind: "question" | "issue"; urgent: boolean; status: RequestStatus; opened_by: Person; assignee: Person | null; device: { id: string; external_id: string; name: string } | null;
  created_at: string; last_activity_at: string; awaiting_since: string | null; solved_at: string | null; closed_at: string | null; solution: string;
}
export interface ServiceMessage { id: number; ts: string; kind: "message" | "photo" | "event"; author_id: string | null; author: string; from_team: boolean; text: string }
export interface ServiceRequestDetail extends ServiceRequest { incident: { id: string; ref: string; title: string; status: string } | null; on_team: boolean; messages: ServiceMessage[] }
export interface Member { id: string; user_id: string; name: string; email: string; role: Role; is_active: boolean }
export interface Scenario { id: string; title: string; device: string; summary: string; failure_after_s: number; duration_s: number; running: boolean; elapsed_s: number | null }
