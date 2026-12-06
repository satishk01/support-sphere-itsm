import { PriorityBadge, StatusChip } from '../components/StatusChip'
import type { Column, FilterField } from '../components/DataTable'

export type CreateField = {
  key: string
  label: string
  type?: 'text' | 'textarea' | 'select'
  options?: string[]
  required?: boolean
}

export type ModuleConfig = {
  title: string
  endpoint: string
  columns: Column[]
  filterFields?: FilterField[]
  quickFilters?: Array<{ label: string; filters: Record<string, any> }>
  basePath: string
  createLabel?: string
  createFields?: CreateField[]
  createTransform?: (values: Record<string, any>) => Record<string, any>
  hasDetail?: boolean
}

const stateOptions = ['new', 'triage', 'in_progress', 'on_hold', 'resolved', 'closed']

export const incidentConfig: ModuleConfig = {
  title: 'Incidents',
  endpoint: '/incidents',
  basePath: '/incidents',
  columns: [
    { key: 'number', label: 'Number' },
    { key: 'subject', label: 'Subject' },
    { key: 'state', label: 'State', render: (r) => <StatusChip value={r.state} /> },
    { key: 'priority', label: 'Priority', render: (r) => <PriorityBadge value={r.priority} /> },
    { key: 'category', label: 'Category' },
    { key: 'created_at', label: 'Created', render: (r) => new Date(r.created_at).toLocaleString() }
  ],
  filterFields: [
    { key: 'state', label: 'State', options: stateOptions },
    { key: 'priority', label: 'Priority', options: ['1', '2', '3', '4'] },
    { key: 'impact', label: 'Impact', options: ['high', 'medium', 'low'] },
    { key: 'urgency', label: 'Urgency', options: ['high', 'medium', 'low'] },
    { key: 'category', label: 'Category', options: ['Access', 'General', 'Hardware', 'Network', 'Software'] }
  ],
  quickFilters: [
    { label: 'Open', filters: { open: 'true' } },
    { label: 'Unassigned', filters: { unassigned: 'true' } },
    { label: 'Major', filters: { major: 'true' } },
    { label: 'P1', filters: { priority: '1' } }
  ],
  createLabel: 'New incident',
  createFields: [
    { key: 'subject', label: 'Subject', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'category', label: 'Category' },
    { key: 'impact', label: 'Impact', type: 'select', options: ['high', 'medium', 'low'] },
    { key: 'urgency', label: 'Urgency', type: 'select', options: ['high', 'medium', 'low'] }
  ],
  createTransform: (v) => ({ ...v, impact: v.impact || 'medium', urgency: v.urgency || 'medium' })
}

export const requestConfig: ModuleConfig = {
  title: 'Service Requests',
  endpoint: '/requests',
  basePath: '/requests',
  columns: [
    { key: 'number', label: 'Number' },
    { key: 'subject', label: 'Subject' },
    { key: 'state', label: 'Stage', render: (r) => <StatusChip value={r.state} /> },
    { key: 'priority', label: 'Priority', render: (r) => <PriorityBadge value={r.priority} /> },
    { key: 'created_at', label: 'Created', render: (r) => new Date(r.created_at).toLocaleString() }
  ],
  filterFields: [{ key: 'state', label: 'Stage', options: ['submitted', 'approval', 'fulfillment', 'completed', 'rejected', 'cancelled'] }]
}

export const problemConfig: ModuleConfig = {
  title: 'Problems',
  endpoint: '/problems',
  basePath: '/problems',
  columns: [
    { key: 'number', label: 'Number' },
    { key: 'subject', label: 'Subject' },
    { key: 'state', label: 'State', render: (r) => <StatusChip value={r.state} /> },
    { key: 'known_error', label: 'Known error', render: (r) => r.known_error ? 'Yes' : 'No' },
    { key: 'created_at', label: 'Created', render: (r) => new Date(r.created_at).toLocaleString() }
  ],
  filterFields: [{ key: 'state', label: 'State', options: ['new', 'investigating', 'known_error', 'resolved', 'closed'] }],
  createLabel: 'New problem',
  createFields: [
    { key: 'subject', label: 'Subject', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'workaround', label: 'Workaround', type: 'textarea' }
  ]
}

export const changeConfig: ModuleConfig = {
  title: 'Changes',
  endpoint: '/changes',
  basePath: '/changes',
  columns: [
    { key: 'number', label: 'Number' },
    { key: 'subject', label: 'Subject' },
    { key: 'state', label: 'State', render: (r) => <StatusChip value={r.state} /> },
    { key: 'type', label: 'Type' },
    { key: 'risk', label: 'Risk', render: (r) => <StatusChip value={r.risk} /> },
    { key: 'created_at', label: 'Created', render: (r) => new Date(r.created_at).toLocaleString() }
  ],
  filterFields: [
    { key: 'state', label: 'State', options: ['draft', 'submitted', 'approved', 'rejected', 'implemented', 'closed'] },
    { key: 'risk', label: 'Risk', options: ['low', 'medium', 'high'] }
  ],
  createLabel: 'New change',
  createFields: [
    { key: 'subject', label: 'Subject', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'type', label: 'Type', type: 'select', options: ['standard', 'normal', 'emergency'] },
    { key: 'risk', label: 'Risk', type: 'select', options: ['low', 'medium', 'high'] },
    { key: 'implementation_notes', label: 'Implementation notes', type: 'textarea' },
    { key: 'backout_notes', label: 'Backout notes', type: 'textarea' }
  ],
  createTransform: (v) => ({ ...v, type: v.type || 'normal', risk: v.risk || 'medium' })
}

export const ciConfig: ModuleConfig = {
  title: 'Configuration Items',
  endpoint: '/cis',
  basePath: '/cmdb',
  columns: [
    { key: 'name', label: 'Name' },
    { key: 'ci_class', label: 'Class' },
    { key: 'status', label: 'Status', render: (r) => <StatusChip value={r.status} /> },
    { key: 'created_at', label: 'Created', render: (r) => new Date(r.created_at).toLocaleString() }
  ],
  filterFields: [{ key: 'status', label: 'Status', options: ['active', 'inactive', 'retired'] }],
  createLabel: 'New CI',
  createFields: [
    { key: 'name', label: 'Name', required: true },
    { key: 'ci_class', label: 'Class', type: 'select', options: ['server', 'application', 'laptop', 'network', 'database'] }
  ],
  createTransform: (v) => ({ ...v, ci_class: v.ci_class || 'server', attributes: {}, relationships: [] })
}

export const kbConfig: ModuleConfig = {
  title: 'Knowledge Articles',
  endpoint: '/kb',
  basePath: '/knowledge',
  columns: [
    { key: 'title', label: 'Title' },
    { key: 'category', label: 'Category' },
    { key: 'status', label: 'Status', render: (r) => <StatusChip value={r.status} /> },
    { key: 'views', label: 'Views' },
    { key: 'helpful_count', label: 'Helpful' }
  ],
  filterFields: [{ key: 'status', label: 'Status', options: ['draft', 'published', 'retired'] }],
  createLabel: 'New article',
  createFields: [
    { key: 'title', label: 'Title', required: true },
    { key: 'category', label: 'Category' },
    { key: 'body', label: 'Body (markdown)', type: 'textarea', required: true },
    { key: 'status', label: 'Status', type: 'select', options: ['draft', 'published'] }
  ],
  createTransform: (v) => ({ ...v, category: v.category || 'General', status: v.status || 'draft', tags: [] })
}

export const improvementConfig: ModuleConfig = {
  title: 'Improvements',
  endpoint: '/improvements',
  basePath: '/improvements',
  hasDetail: false,
  columns: [
    { key: 'title', label: 'Title' },
    { key: 'state', label: 'State', render: (r) => <StatusChip value={r.state} /> },
    { key: 'priority', label: 'Priority', render: (r) => r.priority ? <PriorityBadge value={r.priority} /> : '—' },
    { key: 'due_at', label: 'Due', render: (r) => r.due_at ? new Date(r.due_at).toLocaleString() : '—' },
    { key: 'created_at', label: 'Created', render: (r) => new Date(r.created_at).toLocaleString() }
  ],
  filterFields: [{ key: 'state', label: 'State', options: ['proposed', 'assessing', 'in_progress', 'implemented', 'closed'] }],
  createLabel: 'New improvement',
  createFields: [
    { key: 'title', label: 'Title', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'state', label: 'State', type: 'select', options: ['proposed', 'assessing', 'in_progress', 'implemented', 'closed'] },
    { key: 'priority', label: 'Priority', type: 'select', options: ['1', '2', '3', '4'] },
    { key: 'due_at', label: 'Due at (ISO)' }
  ],
  createTransform: (v) => ({ ...v, state: v.state || 'proposed', priority: v.priority || null, due_at: v.due_at || null })
}

export const releaseConfig: ModuleConfig = {
  title: 'Releases',
  endpoint: '/releases',
  basePath: '/releases',
  hasDetail: false,
  columns: [
    { key: 'name', label: 'Name' },
    { key: 'version', label: 'Version' },
    { key: 'state', label: 'State', render: (r) => <StatusChip value={r.state} /> },
    { key: 'starts_at', label: 'Starts', render: (r) => r.starts_at ? new Date(r.starts_at).toLocaleString() : '—' },
    { key: 'ends_at', label: 'Ends', render: (r) => r.ends_at ? new Date(r.ends_at).toLocaleString() : '—' }
  ],
  filterFields: [{ key: 'state', label: 'State', options: ['planned', 'building', 'testing', 'deployed', 'cancelled'] }],
  createLabel: 'New release',
  createFields: [
    { key: 'name', label: 'Name', required: true },
    { key: 'version', label: 'Version', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'state', label: 'State', type: 'select', options: ['planned', 'building', 'testing', 'deployed', 'cancelled'] },
    { key: 'starts_at', label: 'Starts at (ISO)' },
    { key: 'ends_at', label: 'Ends at (ISO)' }
  ],
  createTransform: (v) => ({ ...v, state: v.state || 'planned', starts_at: v.starts_at || null, ends_at: v.ends_at || null, change_ids: [] })
}
