export enum Priority { P1 = '1', P2 = '2', P3 = '3', P4 = '4' }
export enum IncidentState { NEW = 'new', TRIAGE = 'triage', IN_PROGRESS = 'in_progress', ON_HOLD = 'on_hold', RESOLVED = 'resolved', CLOSED = 'closed' }
export enum RequestStage { SUBMITTED = 'submitted', APPROVAL = 'approval', FULFILLMENT = 'fulfillment', COMPLETED = 'completed', REJECTED = 'rejected', CANCELLED = 'cancelled' }
export enum ChangeState { DRAFT = 'draft', SUBMITTED = 'submitted', APPROVED = 'approved', REJECTED = 'rejected', IMPLEMENTED = 'implemented', CLOSED = 'closed' }

export type Ticket = {
  id: string
  number: string
  subject: string
  description: string
  state: string
  priority?: string
  requester_id: string
  assignee_id?: string
  assignment_group_id?: string
  created_at: string
  updated_at: string
  sla_instances?: Array<{ target_type: string; due_at: string; state: string; elapsed_seconds: number }>
  work_notes?: Array<{ author_id: string; note: string; created_at: string }>
  impact?: string
  urgency?: string
  category?: string
  ci_id?: string
  resolution_notes?: string
  variables?: Record<string, any>
  risk?: string
  type?: string
  incident_ids?: string[]
  root_cause?: string
  workaround?: string
  known_error?: boolean
  ci_ids?: string[]
  major?: boolean
  major_state?: string
  parent_incident_id?: string
  related_incident_ids?: string[]
  items?: any[]
}
