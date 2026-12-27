export interface HealthResponse {
  status: string;
  app: string;
  version: string;
  phase: string;
  host: string;
  port: number;
  vpn_socks_port: number;
  vpn_binary_found: boolean;
  vpn_state: VpnState;
  serving_static_ui?: boolean;
  timestamp: string;
}

export interface HealthResult {
  data: HealthResponse;
  latencyMs: number;
}

export type VpnState = "stopped" | "starting" | "connected" | "stopping" | "error";

export interface VpnStatus {
  state: VpnState;
  binary_found: boolean;
  password_mode: "env" | "cli_legacy" | "unknown";
  isolation_active: boolean;
  pid: number | null;
  username: string | null;
  server: string;
  bind_host: string;
  bind_port: number;
  socks_url: string | null;
  started_at: string | null;
  connected_at: string | null;
  last_error: string | null;
  fake_ip_warning?: string | null;
}

export type NetworkState = "campus_ready" | "public_selection_only" | "offline";

export interface EndpointCheck {
  url: string;
  ok: boolean;
  status_code: number | null;
  latency_ms: number | null;
  error: string | null;
}

export interface NetworkProbeResult {
  state: NetworkState;
  label: string;
  profile_key: string;
  profile_name: string;
  using_vpn_proxy: boolean;
  proxy_url: string | null;
  jw: EndpointCheck;
  ids: EndpointCheck | null;
  checked_at: string;
}

export interface EndpointProfile {
  id: number;
  key: string;
  name: string;
  jw_base_url: string;
  ids_login_url: string;
  default_profile_id: string;
  use_vpn: boolean;
  is_mock: boolean;
  is_active: boolean;
  is_builtin: boolean;
}

export interface AuthStatus {
  authenticated: boolean;
  valid: boolean;
  username: string | null;
  auth_method: "playwright" | "manual_cookie" | null;
  cookie_names: string[];
  masked_cookies: Record<string, string>;
  authenticated_at: string | null;
  last_verified_at: string | null;
  activated_profiles: string[];
}

export interface AuthActionResult {
  ok?: boolean;
  valid?: boolean;
  code: string;
  message: string;
  profile_id?: string;
  redirect_location?: string;
  status?: AuthStatus;
}

export type EventChannel = "vpn" | "network" | "auth" | "selector" | "system";
export type EventLevel = "info" | "success" | "warn" | "error";

export interface EventRecord {
  id: number;
  timestamp: string;
  channel: EventChannel;
  level: EventLevel;
  message: string;
  data?: Record<string, unknown> | null;
}

export interface CourseItem {
  id: number;
  profile_key: string;
  election_profile_id: string;
  course_id: string;
  course_no: string;
  name: string;
  credits: number;
  course_type: string;
  teacher: string;
  std_count: number | null;
  limit_count: number | null;
  remaining: number | null;
  schedule_json: string;
  schedule_text: string;
  updated_at: string;
  wishlist_conflicts?: WishlistConflict[];
}

export interface WishlistConflict {
  course_id: string;
  course_name: string;
  overlap: string;
}

export interface WishlistItem {
  id: number;
  profile_key: string;
  election_profile_id: string;
  course_id: string;
  course_name: string;
  teacher: string;
  credits: number;
  schedule_json: string;
  schedule_text: string;
  priority: number;
  group_name: string;
  status: "pending" | "running" | "success" | "failed" | "skipped";
  last_message: string;
  updated_at: string;
  conflicts: WishlistConflict[];
}

export type SelectorState =
  | "idle"
  | "waiting_schedule"
  | "running"
  | "paused"
  | "success"
  | "cookie_expired"
  | "error";

export type SelectorMode = "scheduled" | "sniper";
export type DispatchOrder = "strict" | "interleaved";
export type SniperStrategy = "poll" | "monitor";

export interface SelectorStatus {
  state: SelectorState;
  running: boolean;
  mode: SelectorMode;
  dispatch_order?: DispatchOrder;
  sniper_strategy?: SniperStrategy;
  auto_skip_conflicts?: boolean;
  prewarmed?: boolean;
  poll_cycles?: number;
  interval_ms: number;
  jitter_ms: number;
  start_at: string | null;
  attempts: number;
  succeeded_count: number;
  failed_count: number;
  current_course: string | null;
  last_error: string | null;
  started_at: string | null;
  profile_key: string | null;
  min_interval_ms: number;
  recovered_items?: number;
  time_offset_ms?: number;
  wishlist_counts: {
    total: number;
    pending: number;
    running: number;
    success: number;
    failed: number;
    skipped?: number;
  };
}

export interface PreflightItemReport {
  id: number;
  election_profile_id: string;
  course_id: string;
  course_name: string;
  group_name: string;
  std_count: number | null;
  limit_count: number | null;
  remaining: number | null;
  available: boolean | null;
}

export interface PreflightResult {
  ok: boolean;
  auth: {
    valid: boolean;
    code: string;
    message: string;
  };
  server_time: ServerTimeResult;
  activation: {
    ok: boolean;
    profile_ids: string[];
    message: string;
  };
  counts_error: string | null;
  summary: {
    total_pending: number;
    available_count: number;
    full_count: number;
    unknown_count: number;
    conflict_items: number;
  };
  items: PreflightItemReport[];
}

export interface MockCourseSummary {
  profile_id: string;
  course_id: string;
  name: string;
  teacher: string;
  std_count: number;
  limit_count: number;
  selected: boolean;
  attempts: number;
}

export interface MockState {
  selection_open: boolean;
  force_cookie_expired: boolean;
  force_rate_limit: boolean;
  auto_release_after_attempts: number;
  profile_ids: string[];
  activated_profiles: string[];
  selected_course_ids: string[];
  courses: MockCourseSummary[];
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });

  if (!response.ok) {
    let message = `HTTP ${response.status}`;
    try {
      const errBody = (await response.json()) as { detail?: string; message?: string };
      message = errBody.detail ?? errBody.message ?? message;
    } catch {
      // Ignore non-JSON error body
    }
    throw new Error(message);
  }

  return (await response.json()) as T;
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResult> {
  const startedAt = performance.now();
  const data = await requestJson<HealthResponse>("/api/health", { method: "GET", signal });
  return {
    data,
    latencyMs: Math.round(performance.now() - startedAt),
  };
}

export function fetchVpnStatus(signal?: AbortSignal): Promise<VpnStatus> {
  return requestJson<VpnStatus>("/api/vpn/status", { method: "GET", signal });
}

export function startVpn(payload: {
  username?: string;
  password?: string;
  server?: string;
  bind_port?: number;
  remember?: boolean;
}): Promise<VpnStatus> {
  return requestJson<VpnStatus>("/api/vpn/start", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function stopVpn(): Promise<VpnStatus> {
  return requestJson<VpnStatus>("/api/vpn/stop", { method: "POST" });
}

export function probeNetwork(): Promise<NetworkProbeResult> {
  return requestJson<NetworkProbeResult>("/api/network/probe", { method: "POST" });
}

export function fetchProfiles(signal?: AbortSignal): Promise<EndpointProfile[]> {
  return requestJson<EndpointProfile[]>("/api/profiles", { method: "GET", signal });
}

export function createProfile(payload: {
  key: string;
  name: string;
  jw_base_url: string;
  ids_login_url: string;
  default_profile_id: string;
  use_vpn: boolean;
}): Promise<EndpointProfile> {
  return requestJson<EndpointProfile>("/api/profiles", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateProfile(
  profileId: number,
  payload: Partial<
    Pick<
      EndpointProfile,
      "name" | "jw_base_url" | "ids_login_url" | "default_profile_id" | "use_vpn"
    >
  >,
): Promise<EndpointProfile> {
  return requestJson<EndpointProfile>(`/api/profiles/${profileId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function activateProfile(profileId: number): Promise<EndpointProfile> {
  return requestJson<EndpointProfile>(`/api/profiles/${profileId}/activate`, {
    method: "POST",
  });
}

export function deleteProfile(profileId: number): Promise<{ ok: boolean; deleted_id: number }> {
  return requestJson<{ ok: boolean; deleted_id: number }>(`/api/profiles/${profileId}`, {
    method: "DELETE",
  });
}

export function fetchAuthStatus(signal?: AbortSignal): Promise<AuthStatus> {
  return requestJson<AuthStatus>("/api/auth/status", { method: "GET", signal });
}

export interface CredentialMetadata {
  supported: boolean;
  saved: boolean;
  username: string | null;
  updated_at: string | null;
}

export function fetchCredentialMetadata(signal?: AbortSignal): Promise<CredentialMetadata> {
  return requestJson<CredentialMetadata>("/api/auth/credentials", { method: "GET", signal });
}

export function saveCredentials(payload: {
  username: string;
  password: string;
}): Promise<CredentialMetadata> {
  return requestJson<CredentialMetadata>("/api/auth/credentials", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function clearCredentials(): Promise<CredentialMetadata> {
  return requestJson<CredentialMetadata>("/api/auth/credentials", { method: "DELETE" });
}

export function loginWithPlaywright(payload: {
  username?: string;
  password?: string;
  headless: boolean;
  remember?: boolean;
}): Promise<AuthActionResult> {
  return requestJson<AuthActionResult>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function importCookie(payload: {
  cookie: string;
  username?: string;
}): Promise<AuthStatus> {
  return requestJson<AuthStatus>("/api/auth/cookie", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function verifySession(): Promise<AuthActionResult> {
  return requestJson<AuthActionResult>("/api/auth/verify", { method: "POST" });
}

export function activateEamsProfile(profileId?: string): Promise<AuthActionResult> {
  return requestJson<AuthActionResult>("/api/auth/activate-profile", {
    method: "POST",
    body: JSON.stringify({ profile_id: profileId || null }),
  });
}

export function logoutAuth(): Promise<AuthStatus> {
  return requestJson<AuthStatus>("/api/auth/logout", { method: "POST" });
}

export function fetchRecentEvents(limit = 50): Promise<EventRecord[]> {
  return requestJson<EventRecord[]>(`/api/events/recent?limit=${limit}`, { method: "GET" });
}

export function createEventStream(replay = 50): EventSource {
  return new EventSource(`/api/events/stream?replay=${replay}`);
}

export interface DiscoveredProfile {
  profile_id: string;
  name: string;
  category?: string;
  time_range: string;
}

export interface DiscoverProfilesResponse {
  ok: boolean;
  rounds: DiscoveredProfile[];
  message: string;
}

export function discoverElectionProfiles(): Promise<DiscoverProfilesResponse> {
  return requestJson<DiscoverProfilesResponse>("/api/courses/discover-profiles", {
    method: "GET",
  });
}

export function syncCourses(electionProfileId: string): Promise<{
  ok: boolean;
  count: number;
  election_profile_id: string;
  updated_at: string;
}> {
  return requestJson("/api/courses/sync", {
    method: "POST",
    body: JSON.stringify({ election_profile_id: electionProfileId }),
  });
}

export function fetchCourses(params: {
  keyword?: string;
  course_type?: string;
  election_profile_id?: string;
  only_available?: boolean;
}): Promise<CourseItem[]> {
  const qs = new URLSearchParams();
  if (params.keyword) qs.set("keyword", params.keyword);
  if (params.course_type) qs.set("course_type", params.course_type);
  if (params.election_profile_id) qs.set("election_profile_id", params.election_profile_id);
  if (params.only_available) qs.set("only_available", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<CourseItem[]>(`/api/courses${suffix}`, { method: "GET" });
}

export function refreshCourseCounts(): Promise<{ ok: boolean; updated: number; updated_at: string }> {
  return requestJson("/api/courses/refresh-counts", { method: "POST" });
}

export function fetchWishlist(): Promise<WishlistItem[]> {
  return requestJson<WishlistItem[]>("/api/selector/wishlist", { method: "GET" });
}

export function addWishlistItem(payload: {
  election_profile_id: string;
  course_id: string;
  course_name?: string;
  group_name?: string;
}): Promise<WishlistItem> {
  return requestJson<WishlistItem>("/api/selector/wishlist", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateWishlistItem(
  itemId: number,
  patch: { group_name?: string },
): Promise<WishlistItem[]> {
  return requestJson<WishlistItem[]>(`/api/selector/wishlist/${itemId}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function reorderWishlist(itemIds: number[]): Promise<WishlistItem[]> {
  return requestJson<WishlistItem[]>("/api/selector/wishlist/reorder", {
    method: "PUT",
    body: JSON.stringify({ item_ids: itemIds }),
  });
}

export function deleteWishlistItem(itemId: number): Promise<{ ok: boolean; deleted_id: number }> {
  return requestJson(`/api/selector/wishlist/${itemId}`, { method: "DELETE" });
}

export function clearWishlist(): Promise<{ ok: boolean; deleted_count: number }> {
  return requestJson("/api/selector/wishlist", { method: "DELETE" });
}

export function resetWishlistStatus(): Promise<WishlistItem[]> {
  return requestJson<WishlistItem[]>("/api/selector/wishlist/reset-status", { method: "POST" });
}

export function fetchSelectorStatus(): Promise<SelectorStatus> {
  return requestJson<SelectorStatus>("/api/selector/status", { method: "GET" });
}

export function startSelector(payload: {
  mode: SelectorMode;
  interval_ms: number;
  jitter_ms: number;
  start_at?: string | null;
  dispatch_order?: DispatchOrder;
  sniper_strategy?: SniperStrategy;
  auto_skip_conflicts?: boolean;
}): Promise<SelectorStatus> {
  return requestJson<SelectorStatus>("/api/selector/start", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function runSelectorPreflight(): Promise<PreflightResult> {
  return requestJson<PreflightResult>("/api/selector/preflight", { method: "POST" });
}

export function stopSelector(): Promise<SelectorStatus> {
  return requestJson<SelectorStatus>("/api/selector/stop", { method: "POST" });
}

export function fetchMockState(): Promise<MockState> {
  return requestJson<MockState>("/api/mock/control/state", { method: "GET" });
}

export function updateMockConfig(
  payload: Partial<
    Pick<
      MockState,
      | "selection_open"
      | "force_cookie_expired"
      | "force_rate_limit"
      | "auto_release_after_attempts"
    >
  >,
): Promise<MockState> {
  return requestJson<MockState>("/api/mock/control/config", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function releaseMockSeat(courseId: string): Promise<{ state: MockState }> {
  return requestJson(`/api/mock/control/release-seat/${encodeURIComponent(courseId)}`, {
    method: "POST",
  });
}

export function resetMockState(): Promise<MockState> {
  return requestJson<MockState>("/api/mock/control/reset", { method: "POST" });
}

export interface AppSettings {
  webhook_url: string;
  webhook_enabled: boolean;
  default_interval_ms: number;
  default_jitter_ms: number;
}

export interface SelectionRun {
  id: number;
  profile_key: string;
  mode: SelectorMode;
  state: string;
  interval_ms: number;
  jitter_ms: number;
  attempts: number;
  succeeded_count: number;
  failed_count: number;
  last_error: string;
  started_at: string;
  ended_at: string;
}

export interface ServerTimeResult {
  ok: boolean;
  local_time: string;
  server_time: string | null;
  offset_ms: number;
  rtt_ms: number | null;
  source: string;
  error: string | null;
}

export function fetchAppSettings(): Promise<AppSettings> {
  return requestJson<AppSettings>("/api/settings", { method: "GET" });
}

export function updateAppSettings(patch: Partial<AppSettings>): Promise<AppSettings> {
  return requestJson<AppSettings>("/api/settings", {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function testWebhook(webhookUrl?: string): Promise<{ ok: boolean; message: string }> {
  return requestJson("/api/settings/test-webhook", {
    method: "POST",
    body: JSON.stringify({ webhook_url: webhookUrl || null }),
  });
}

export function fetchSelectorRuns(limit = 15): Promise<SelectionRun[]> {
  return requestJson<SelectionRun[]>(`/api/selector/runs?limit=${limit}`, { method: "GET" });
}

export function syncServerTime(): Promise<ServerTimeResult> {
  return requestJson<ServerTimeResult>("/api/selector/server-time", { method: "GET" });
}

export function mockQuickLogin(): Promise<{ ok: boolean; status: AuthStatus }> {
  return requestJson("/api/mock/control/quick-login", { method: "POST" });
}

export interface GradeItem {
  semester: string;
  course_code: string;
  course_no: string;
  course_name: string;
  course_type: string;
  credits: number | null;
  score: string;
  score_initial: string;
  score_final: string;
  gpa: number | null;
  pending?: boolean;
  retake_passed: boolean;
  failed: boolean;
}

export interface GradesResponse {
  items: GradeItem[];
  summary: {
    total_courses: number;
    total_credits: number;
    weighted_gpa: number | null;
    failed_count: number;
    retake_count: number;
  };
  semester_id: string;
  semester_hint: string;
}

export type PlanCourseStatus = "in_progress" | "uncompleted" | "retake" | "grade_label" | "passed";

export interface PlanCourse {
  course_code: string;
  course_name: string;
  credits: number | null;
  score_raw: string;
  status: PlanCourseStatus;
  status_label: string;
  category: string;
}

export interface PlanCategory {
  name: string;
  cells: string[];
  required_credits: number | null;
  completed_credits: number | null;
  deficit_credits: number | null;
  deficit_text: string;
  has_deficit: boolean;
  status: "deficit" | "completed" | "normal";
  pending_count: number;
  courses: PlanCourse[];
}

export interface PlanResponse {
  categories: PlanCategory[];
  pending_courses: PlanCourse[];
  raw_rows: string[][];
  total_categories: number;
  deficit_categories: number;
  completed_categories: number;
  pending_count: number;
  in_progress_count: number;
  retake_count: number;
  uncompleted_count: number;
}

export interface ExamItem {
  course_no: string;
  course_name: string;
  exam_type: string;
  exam_date: string;
  exam_time: string;
  room: string;
  seat: string;
  status: string;
}

export interface ExamsResponse {
  items: ExamItem[];
  total: number;
  semester_id: string;
  semester_hint: string;
}

export function fetchGrades(semester = ""): Promise<GradesResponse> {
  const qs = semester.trim() ? `?semester=${encodeURIComponent(semester.trim())}` : "";
  return requestJson<GradesResponse>(`/api/academic/grades${qs}`, { method: "GET" });
}

export function fetchPlan(): Promise<PlanResponse> {
  return requestJson<PlanResponse>("/api/academic/plan", { method: "GET" });
}

export function fetchExams(semester = ""): Promise<ExamsResponse> {
  const qs = semester.trim() ? `?semester=${encodeURIComponent(semester.trim())}` : "";
  return requestJson<ExamsResponse>(`/api/academic/exams${qs}`, { method: "GET" });
}

export function getExamsIcsUrl(semester = ""): string {
  const qs = semester.trim() ? `?semester=${encodeURIComponent(semester.trim())}` : "";
  return `/api/academic/exams.ics${qs}`;
}
