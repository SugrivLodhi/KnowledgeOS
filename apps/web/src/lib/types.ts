/** Friendly aliases over the OpenAPI-generated schema (npm run gen:api regenerates it). */
import type { components } from "./api-schema";

type S = components["schemas"];

export type User = S["UserOut"];
export type Me = S["MeOut"];
export type Membership = S["MembershipOut"];
export type TokenResponse = S["TokenResponse"];
export type OrgRole = S["OrgRole"];
export type WorkspaceRole = S["WorkspaceRole"];
export type Org = S["OrgOut"];
export type Member = S["MemberOut"];
export type Invitation = S["InvitationOut"];
export type InvitationCreated = S["InvitationCreated"];
export type Workspace = S["WorkspaceOut"];
export type WorkspaceMember = S["WorkspaceMemberOut"];
export type KnowledgeBase = S["KnowledgeBaseOut"];
export type Document = S["DocumentOut"];
export type DocumentDetail = S["DocumentDetail"];
export type DocumentVersion = S["DocumentVersionOut"];
export type DocumentStatus = S["DocumentStatus"];
export type Chunk = S["ChunkOut"];
export type IngestionJob = S["IngestionJobOut"];
export type PermissionGrant = S["PermissionGrant"];
export type UploadResult = S["UploadResult"];
export type SearchResponse = S["SearchResponse"];
export type RetrievedChunk = S["RetrievedChunk"];
export type Citation = S["Citation"];
export type Assistant = S["AssistantOut"];
export type AssistantCreate = S["AssistantCreate"];
export type AssistantSettings = S["AssistantSettings"];
export type ModelsInfo = S["ModelsOut"];
export type ToolCatalogEntry = S["ToolCatalogEntry"];
export type Tool = S["ToolOut"];
export type Conversation = S["ConversationOut"];
export type ConversationDetail = S["ConversationDetail"];
export type Message = S["MessageOut"];
export type AgentRun = S["app__modules__agents__service__RunOut"];
export type AgentRunDetail = S["app__modules__agents__service__RunDetail"];
export type RunStatus = S["RunStatus"];
export type Step = S["StepOut"];
export type Approval = S["ApprovalOut"];
export type McpServer = S["McpServerOut"];
export type Memory = S["MemoryOut"];
export type EvalDataset = S["DatasetOut"];
export type EvalCase = S["CaseOut"];
export type EvalCaseIn = S["CaseIn"];
export type EvalRun = S["app__modules__evals__schemas__RunOut"];
export type EvalRunDetail = S["app__modules__evals__schemas__RunDetail"];
export type EvalRunConfig = S["RunConfig"];
export type UsageSummary = S["UsageSummary"];
export type Quota = S["QuotaOut"];
export type AuditLog = S["AuditLogOut"];
export type UserActivity = S["UserActivity"];
export type Overview = S["Overview"];
export type Plan = S["PlanOut"];
export type Subscription = S["SubscriptionOut"];
export type Checkout = S["CheckoutOut"];
export type Invoice = S["InvoiceOut"];
export type InvoiceDetail = S["InvoiceDetail"];
export type PlatformOverview = S["PlatformOverview"];
export type PlatformOrg = S["PlatformOrg"];
export type BillingCycle = "monthly" | "yearly";

export interface Page<T> {
  items: T[];
  next_cursor?: string | null;
}

/** RFC 7807 problem body returned by the API on errors. */
export interface Problem {
  type?: string;
  title?: string;
  status: number;
  detail?: string;
  code?: string;
  request_id?: string;
  errors?: { loc: (string | number)[]; msg: string }[];
  [key: string]: unknown;
}
