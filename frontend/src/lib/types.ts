// Mirrors backend/app/models.py and the API responses.

import type { Text } from "./i18n";

export type { Text };

export type Source = "xe" | "spitogatos";
export type Transaction = "sale" | "rent";
export type Category = "residential" | "commercial" | "land";

export interface Area {
  label: string;
  name: string;
  city?: string | null;
  county?: string | null;
  crm_location_id?: number | null;
  region_id?: number | null;
  county_id?: number | null;
  city_id?: number | null;
  district_id?: number | null;
  path?: string;
}

export interface SearchCriteria {
  transaction: Transaction;
  category: Category;
  property_types: string[];
  areas: Area[];
  price_min?: number | null;
  price_max?: number | null;
  size_min?: number | null;
  size_max?: number | null;
  bedrooms_min?: number | null;
  bedrooms_max?: number | null;
  bathrooms_min?: number | null;
  year_min?: number | null;
  /** -1 = basement, 0 = ground floor, 1… = floor number. */
  floor_min?: number | null;
  floor_max?: number | null;
  /** Only ads created on the site in the last N days. */
  posted_within_days?: number | null;
  /** With posted_within_days: also older ads changed in the period (kept only if they update a CRM listing). */
  include_changed?: boolean;
  sources: Source[];
  max_results: number;
  max_pages?: number;
}

export interface Owner {
  name?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  phone?: string | null;
  email?: string | null;
  crm_first_name?: string | null;
  crm_last_name?: string | null;
  gender?: Gender | null;
}

export type Gender = "male" | "female";

export interface NameModelStatus {
  state: "missing" | "downloading" | "verifying" | "ready" | "error";
  model: string;
  size: number;
  downloaded: number;
  error?: { message: Text; hint?: Text; details?: string } | null;
}

export interface NameTryResult {
  name: string | null;
  lastname: string;
  gender: Gender | null;
  source: "model" | "rules" | "none";
}

export interface ListingLocation {
  area?: string | null;
  subarea?: string | null;
  address?: string | null;
  street?: string | null;
  street_no?: string | null;
  zipcode?: string | null;
  lat?: number | null;
  lng?: number | null;
  exact: boolean;
  /** The wider places the site puts the ad in (tells same-name places apart). */
  context?: string | null;
}

export interface CRMMatch {
  location_id?: number | null;
  location_label?: string | null;
  existing_customer_id?: number | null;
  existing_customer_name?: string | null;
  /** The same property is already in the CRM: adding this ad updates that listing. */
  existing_listing_id?: number | null;
  existing_listing_code?: string | null;
  new_contact_name?: string | null;
  listing_id?: number | null;
  listing_code?: string | null;
  customer_id?: number | null;
  customer_created: boolean;
  photos_uploaded: number;
  url?: string | null;
}

export type ListingStatus = "found" | "duplicate" | "invalid" | "submitting" | "submitted" | "updated" | "failed" | "skipped";

export interface Listing {
  uid: string;
  source: Source;
  source_label: string;
  source_id: string;
  source_url: string;
  transaction: Transaction;
  category: Category;
  property_type: string;
  property_type_label: string;
  title: string;
  description: string;
  price?: number | null;
  size_sqm?: number | null;
  bedrooms?: number | null;
  bathrooms?: number | null;
  wc?: number | null;
  kitchens?: number | null;
  living_rooms?: number | null;
  floor?: string | null;
  levels?: number | null;
  year_built?: number | null;
  renovation_year?: number | null;
  under_construction: boolean;
  energy_class?: string | null;
  heating_type?: string | null;
  heating_medium?: string | null;
  condition?: string | null;
  furnished?: string | null;
  parking?: string | null;
  view?: string | null;
  orientation?: string | null;
  frames?: string | null;
  flooring?: string | null;
  plot_area?: number | null;
  monthly_fees?: number | null;
  features: Record<string, boolean>;
  images: string[];
  /** The same property's ads on the other site, merged into this one (their links go into the remarks). */
  other_urls: string[];
  owner: Owner;
  location: ListingLocation;
  created_at?: string | null;
  published_at?: string | null;
  status: ListingStatus;
  status_reason: Text;
  /** Created before the searched period but changed within it: it updates a CRM listing. */
  older_ad?: boolean;
  warnings: Text[];
  selected: boolean;
  crm: CRMMatch;
  summary_text: string;
  raw?: Record<string, unknown>;
}

export type StepStatus = "pending" | "running" | "done" | "error" | "warning" | "skipped";

export interface Step {
  id: string;
  label: Text;
  status: StepStatus;
  message: Text;
  current?: number | null;
  total?: number | null;
  started_at?: string;
  finished_at?: string;
  error?: AppErrorInfo;
}

export interface AppErrorInfo {
  code: string;
  title: Text;
  message: Text;
  hint?: Text;
  details?: string;
  time?: string;
}

export type JobState = "running" | "review" | "submitting" | "done" | "error" | "cancelled";

/** "search": search → review → add. "manual": pasted ad links, added to the CRM straight away. */
export type JobKind = "search" | "manual";

export interface JobSnapshot {
  id: string;
  created_at: string;
  kind: JobKind;
  /** Manual upload: the ad links being uploaded. */
  links: string[];
  state: JobState;
  criteria: SearchCriteria;
  steps: Step[];
  listings: Listing[];
  error: AppErrorInfo | null;
  warnings: AppErrorInfo[];
  summary: Record<string, number | boolean>;
  test_run: boolean;
  attention?: Attention | null;
  event_count: number;
}

/** Something the user has to do right now, e.g. answer a site's "are you a person?" check. */
export interface Attention {
  site: string;
  title: Text;
  message: Text;
}

export interface LogEntry {
  time: string;
  level: string;
  logger: string;
  message: string;
}

export interface JobEvent {
  seq: number;
  time: string;
  type: "step" | "listing" | "warning" | "error" | "state" | "log" | "attention";
  attention?: Attention | null;
  step?: Step;
  listing?: Listing;
  warning?: AppErrorInfo;
  error?: AppErrorInfo;
  state?: JobState;
  summary?: Record<string, number | boolean>;
  level?: string;
  logger?: string;
  message?: string;
}

export interface Settings {
  crm_base_url: string;
  crm_username: string;
  crm_password: string;
  crm_password_set: boolean;
  chrome_path: string;
  show_browser: boolean;
  max_photos: number;
  pace: number;
  dry_run: boolean;
}

export interface Meta {
  version: string;
  property_types: Record<Category, { value: string; label: string }[]>;
  feature_labels: Record<string, string>;
  default_areas: string[];
}

export interface LedgerRow {
  id: number;
  uid: string;
  source: Source;
  source_url: string;
  summary: string;
  owner: string;
  status: string;
  error?: string | null;
  crm_listing_id?: number | null;
  crm_listing_code?: string | null;
  crm_customer_id?: number | null;
  customer_created: number;
  photos: number;
  test_run: number;
  /** "created" by AutoListing, or "updated" (an existing listing it only updated: never deleted). */
  action: "created" | "updated";
  job_id: string;
  created_at: string;
  deleted_at?: string | null;
}

/** The ads a pasted text links to (manual upload). */
export interface AdLinks {
  links: { source: Source; id: string; url: string }[];
  /** Links that are not an xe.gr / spitogatos.gr ad. */
  rejected: string[];
}

// --- bulk editor (backend app/bulk.py) ---------------------------------------------------

export interface BulkFilters {
  transaction?: number | null;
  statuses: number[];
  areas: Area[];
  price_min?: number | null;
  price_max?: number | null;
  size_min?: number | null;
  size_max?: number | null;
  agent_id?: number | null;
  created_from?: string | null;
  created_to?: string | null;
  address?: string | null;
  owner?: string | null;
  limit: number;
}

export type BulkKind = "price" | "status" | "owner_agent" | "service_agent" | "street" | "contact_name" | "delete";

export interface BulkOperation {
  kind: BulkKind;
  price_mode?: "set" | "percent" | "amount";
  value?: number | null;
  status_id?: number | null;
  agent_id?: number | null;
  find?: string;
  replace?: string;
  office_format?: boolean;
}

export interface BulkMeta {
  statuses: { id: number; name: string }[];
  agents: { id: number; name: string }[];
  columns: { key: string; en: string; el: string }[];
  default_columns: string[];
  dry_run: boolean;
}

/** One listing of the CRM search, by column key (plus its CRM id in `_id`). */
export type BulkRow = { _id: number } & Record<string, string | number | null>;

export interface BulkSearchResult {
  rows: BulkRow[];
  total: number;
  truncated: boolean;
}

export interface BulkChange {
  target: "listing" | "contact";
  id: number;
  code?: string | null;
  label: string;
  before: string;
  after: string;
}

export interface BulkTask {
  id: string;
  kind: BulkKind;
  state: "running" | "done" | "stopped" | "error";
  total: number;
  done: number;
  failed: number;
  results: { id: number; code?: string | null; label: string; status: "done" | "failed" | "unchanged" | "dry_run"; error?: Text | null }[];
  message?: Text | null;
}
