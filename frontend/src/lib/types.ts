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
  /** The columns the answer's rows carry (those the grid rows have; the rest come page by page). */
  columns?: string[];
  lang?: string;
}

export type BulkKind = "price" | "status" | "owner_agent" | "service_agent" | "street" | "contact_name" | "delete" | "fields";

/** What a field of the catalog holds (decides the actions and the value input). */
export type FieldKind = "number" | "decimal" | "text" | "longtext" | "bool" | "choice" | "date";
export type EditAction = "set" | "clear" | "replace" | "prepend" | "append" | "add" | "percent";

/** A field of a CRM listing that the table can show and (when `editable`) the field editor can change. */
export interface BulkField {
  /** `code`… (computed columns), `f:<form key>`, `d:<read-only key>`, `t:<tag id>`, `e:<owner link key>`. */
  key: string;
  en: string;
  el: string;
  group: string;
  kind: FieldKind;
  editable: boolean;
  /** The grid rows have it (no ListingDetailsFull read needed). */
  in_row: boolean;
  options: { value: string; label: string }[] | null;
  /** Offered as a column of the table / file. */
  column: boolean;
}

export interface FieldEdit {
  field: string;
  action: EditAction;
  value?: string | number | boolean | null;
  find?: string;
  replace?: string;
}

export interface BulkOperation {
  kind: BulkKind;
  price_mode?: "set" | "percent" | "amount";
  value?: number | null;
  status_id?: number | null;
  agent_id?: number | null;
  find?: string;
  replace?: string;
  office_format?: boolean;
  edits?: FieldEdit[];
}

export interface BulkMeta {
  statuses: { id: number; name: string }[];
  agents: { id: number; name: string }[];
  columns: { key: string; en: string; el: string }[];
  fields: BulkField[];
  /** Names of the field groups (BulkField.group). */
  groups: Record<string, { en: string; el: string }>;
  default_columns: string[];
  dry_run: boolean;
}

export type BulkCell = string | number | null;

/** One listing of the CRM search, by column key (plus its CRM id in `_id`). */
export type BulkRow = { _id: number } & Record<string, BulkCell>;

export interface BulkSearchResult {
  rows: BulkRow[];
  total: number;
  truncated: boolean;
}

/** Progress of the ListingDetailsFull reads the backend is doing (values, export, preview). */
export interface BulkReading {
  done: number;
  total: number;
}

export interface BulkChange {
  target: "listing" | "contact";
  id: number;
  code?: string | null;
  label: string;
  before: string;
  after: string;
  /** Field edits: every field that changes on this listing. */
  fields?: { key: string; en: string; el: string; before: string; after: string }[];
}

/** A full export of listings into a password-protected .alx file (GET /api/bulk/full-export). */
export interface FullExportTask {
  id: string;
  state: "running" | "done" | "cancelled" | "error";
  total: number;
  done: number;
  failed: number;
  photos: number;
  bytes: number;
  problems: { code: string; error: Text }[];
  message?: Text | null;
  file_name: string;
  size: number;
  started_at: string;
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

// --- AutoRequest: a buyer's request (Ζήτηση) read from text or an autorequest: link ---------------------
export type RequestSource = "spitogatos" | "notes" | "link";

export interface RequestDraft {
  source: RequestSource;
  source_code: string | null;
  submitted: string | null;
  name: string | null;
  phone: string | null;
  email: string | null;
  listing_type: "sale" | "rent";
  property_types: string[];
  price_min: number | null;
  price_max: number | null;
  size_min: number | null;
  size_max: number | null;
  areas: string[];
  area_guesses: string[];
  area_context: string | null;
  bedrooms_min: number | null;
  bathrooms_min: number | null;
  year_min: number | null;
  floor_min: number | null;
  parking: boolean | null;
  elevator: boolean | null;
  storage: boolean | null;
  furnished: boolean | null;
  pets: boolean | null;
  autonomous_heating: boolean | null;
  message: string | null;
  summary_line: string | null;
  contact_hours: string | null;
  /** The office's "ΖΗΤΗΣΗ <id>" mark: already in the CRM as this request. */
  existing_request_id: number | null;
  notes: string;
  from_model: string[];
  guessed: string[];
}

export interface RequestLocation {
  name: string;
  written?: string | null;
  label: string;
  path?: string | null;
  region_id: number;
  county_id: number;
  city_id?: number | null;
  district_id?: number | null;
  crm_location_id?: number | null;
  county?: string | null;
}

export interface RequestSummary {
  id: number;
  url: string;
  summary: string;
  created: string | null;
  agent: string | null;
  status: string | null;
}

export interface RequestContact {
  existing_id: number | null;
  existing_name: string | null;
  existing_requests: RequestSummary[];
  last_name: string | null;
  first_name: string | null;
  gender: "male" | "female" | null;
  name_source: string | null;
}

export interface PreparedRequest {
  draft: RequestDraft;
  locations: RequestLocation[];
  unmatched: string[];
  contact: RequestContact;
  /** Saved before: by AutoRequest, or the office's "ΖΗΤΗΣΗ <id>" mark (noted). */
  duplicate: { request_id: number; url: string; created_at: string | null; noted: boolean } | null;
  agent_id: number | null;
  agent_unknown: string | null;
  unknown_params: string[];
  warnings: Text[];
  /** A link may save it straight away: an area and the size are there, not saved before. */
  ready: boolean;
}

export interface RequestMatch {
  id: number;
  code: string;
  url: string;
  type: string | null;
  deal: string | null;
  place: string | null;
  address: string | null;
  price: number | null;
  size: number | null;
  status: string | null;
  status_id: number | null;
  photo: string | null;
  updated: string | null;
}

export interface SavedRequest {
  request_id?: number;
  url?: string;
  contact_id?: number;
  contact_created?: boolean;
  warnings?: Text[];
  matches?: RequestMatch[];
  duplicate?: boolean;
  dry_run?: boolean;
  /** Who got it: chosen, ΓΡΑΜΜΑΤΕΑΣ (no matches), or the agent of most matching listings. */
  agent?: { id: number; name: string | null; reason: "chosen" | "secretary" | "matches"; matches: number };
}

/** The requests read from a paste or a link (rules only; each is prepared on its own). */
export interface ParsedRequests {
  drafts: RequestDraft[];
  agent?: string | null;
  unknown_params?: string[];
}

export interface SaveRequestBody {
  draft: RequestDraft;
  locations: RequestLocation[];
  /** null: automatic (ΓΡΑΜΜΑΤΕΑΣ, then the agent of most matching listings). */
  agent_id: number | null;
  status_id: number;
  contact_id: number | null;
  last_name: string | null;
  first_name: string | null;
  gender: "male" | "female" | null;
}

export interface RequestMeta {
  agents: { id: number; name: string }[];
  secretary_id: number | null;
  statuses: { id: number; name: string }[];
  property_types: Record<string, { label: string; category: Category }>;
  dry_run: boolean;
  model_ready: boolean;
  today: string;
}

/** An autorequest: link handed over by the desktop app. */
export interface OpenedRequest {
  kind: "details" | "freeform";
  params: Record<string, string[]>;
}
