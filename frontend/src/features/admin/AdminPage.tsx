import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Box, Button, Card, CardContent, Chip, Tab, Tabs, Typography } from '@mui/material'
import { getList, post } from '../../api/client'
import { StatusChip } from '../../components/StatusChip'
import AdminCrudTable, { type AdminField } from './AdminCrudTable'
import DataTable from '../../components/DataTable'

function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: async () => (await fetch('/health')).json(),
    refetchInterval: 15000
  })
}

const statusColumn = { key: 'active', label: 'Status', render: (r: any) => <StatusChip value={r.active ? 'active' : 'retired'} /> }

export default function AdminPage() {
  const [tab, setTab] = useState(0)
  const queryClient = useQueryClient()
  const { data: health } = useHealth()
  const { data: users } = useQuery({ queryKey: ['admin-user-options'], queryFn: () => getList('/users', { page_size: 200 }) })
  const { data: groups } = useQuery({ queryKey: ['admin-group-options'], queryFn: () => getList('/groups', { page_size: 200 }) })
  const { data: services } = useQuery({ queryKey: ['admin-service-options'], queryFn: () => getList('/services', { page_size: 200 }) })
  const { data: cis } = useQuery({ queryKey: ['admin-ci-options'], queryFn: () => getList('/cis', { page_size: 200 }) })
  const { data: schedules } = useQuery({ queryKey: ['admin-schedule-options'], queryFn: () => getList('/schedules', { page_size: 200 }) })
  const { data: vendors } = useQuery({ queryKey: ['admin-vendor-options'], queryFn: () => getList('/vendors', { page_size: 200 }) })
  const { data: contracts } = useQuery({ queryKey: ['admin-contract-options'], queryFn: () => getList('/contracts', { page_size: 200 }) })
  const userOptions = (users?.items || []).map((user: any) => ({ value: user.id, label: `${user.name} (${user.email})` }))
  const groupOptions = (groups?.items || []).map((group: any) => ({ value: group.id, label: group.name }))
  const serviceOptions = (services?.items || []).map((service: any) => ({ value: service.id, label: service.name }))
  const ciOptions = (cis?.items || []).map((ci: any) => ({ value: ci.id, label: ci.name }))
  const scheduleOptions = (schedules?.items || []).map((schedule: any) => ({ value: schedule.id, label: schedule.name }))
  const vendorOptions = (vendors?.items || []).map((vendor: any) => ({ value: vendor.id, label: vendor.name }))
  const contractOptions = (contracts?.items || []).map((contract: any) => ({ value: contract.id, label: contract.name }))
  const runDiscovery = async (source: any) => {
    await post(`/discovery-sources/${source.id}/run`)
    queryClient.invalidateQueries({ queryKey: ['table', '/discovery-runs'] })
    queryClient.invalidateQueries({ queryKey: ['table', '/discovered-resources'] })
    queryClient.invalidateQueries({ queryKey: ['table', '/discovery-sources'] })
  }

  const userFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'email', label: 'Email', required: true },
    { key: 'password', label: 'Password', requiredOnCreate: true, omitWhenBlank: true, helperText: 'Leave blank when editing to keep the current password' },
    { key: 'roles', label: 'Roles', type: 'multiselect', options: ['end_user', 'agent', 'manager', 'admin'], required: true },
    { key: 'group_ids', label: 'Groups', type: 'multiselect', options: groupOptions },
    { key: 'title', label: 'Title' },
    { key: 'department', label: 'Department' },
    { key: 'manager_id', label: 'Manager', type: 'select', options: userOptions },
    { key: 'location', label: 'Location' },
    { key: 'phone', label: 'Phone' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const groupFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'type', label: 'Type', type: 'select', options: ['assignment', 'approval'], required: true },
    { key: 'member_ids', label: 'Members', type: 'multiselect', options: userOptions },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const slaFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'applies_to_type', label: 'Applies to', type: 'select', options: ['incident', 'request', 'change'], required: true },
    { key: 'priority', label: 'Priority', type: 'select', options: ['1', '2', '3', '4'], required: true },
    { key: 'response_minutes', label: 'Response minutes', type: 'number', required: true },
    { key: 'resolution_minutes', label: 'Resolution minutes', type: 'number', required: true },
    { key: 'conditions', label: 'Conditions', type: 'json', helperText: 'Example: {"category":"Network","impact":"high"}' },
    { key: 'schedule_id', label: 'Schedule', type: 'select', options: scheduleOptions },
    { key: 'business_hours', label: 'Business hours only', type: 'boolean' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const catalogFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'short_description', label: 'Short description', required: true },
    { key: 'category', label: 'Category', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'fulfillment_group_id', label: 'Fulfillment group', type: 'select', options: groupOptions },
    { key: 'requires_approval', label: 'Requires approval', type: 'boolean' },
    { key: 'approver_id', label: 'Approver', type: 'select', options: userOptions },
    { key: 'approver_group_id', label: 'Approver group', type: 'select', options: groupOptions },
    { key: 'delivery_minutes', label: 'Delivery minutes', type: 'number' },
    { key: 'variable_schema', label: 'Variable schema', type: 'json', helperText: 'Example: [{"name":"application","label":"Application","type":"text","required":true}]' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const serviceFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'type', label: 'Type', type: 'select', options: ['business', 'technical'], required: true },
    { key: 'owner_id', label: 'Owner', type: 'select', options: userOptions },
    { key: 'operational_status', label: 'Operational status', type: 'select', options: ['operational', 'degraded', 'outage'] },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const offeringFields: AdminField[] = [
    { key: 'service_id', label: 'Service', type: 'select', options: serviceOptions, required: true },
    { key: 'name', label: 'Name', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'tier', label: 'Tier', type: 'select', options: ['standard', 'premium', 'enterprise'] },
    { key: 'price', label: 'Price', type: 'number' },
    { key: 'commitment', label: 'Commitment' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const scheduleFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'timezone', label: 'Timezone', required: true },
    { key: 'workdays', label: 'Workdays (0=Mon)', type: 'list', helperText: 'Comma-separated weekday numbers, e.g. 0,1,2,3,4' },
    { key: 'start_time', label: 'Start time', required: true },
    { key: 'end_time', label: 'End time', required: true },
    { key: 'holidays', label: 'Holidays', type: 'list', helperText: 'Comma-separated YYYY-MM-DD dates' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const routingFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'record_type', label: 'Record type', type: 'select', options: ['incident', 'request', 'change'], required: true },
    { key: 'conditions', label: 'Conditions', type: 'json', helperText: 'Example: {"category":"Network","priority":"1"}' },
    { key: 'assignment_group_id', label: 'Assignment group', type: 'select', options: groupOptions },
    { key: 'assignee_id', label: 'Assignee', type: 'select', options: userOptions },
    { key: 'priority', label: 'Rule priority', type: 'number', required: true },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const skillFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'category', label: 'Category', required: true },
    { key: 'user_ids', label: 'Users', type: 'multiselect', options: userOptions },
    { key: 'group_ids', label: 'Groups', type: 'multiselect', options: groupOptions },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const shiftFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'group_id', label: 'Group', type: 'select', options: groupOptions, required: true },
    { key: 'member_ids', label: 'On-call members', type: 'multiselect', options: userOptions },
    { key: 'timezone', label: 'Timezone', required: true },
    { key: 'starts_at', label: 'Starts at (ISO)', required: true },
    { key: 'ends_at', label: 'Ends at (ISO)', required: true },
    { key: 'rotation', label: 'Rotation', type: 'select', options: ['daily', 'weekly', 'monthly'] },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const vendorFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'website', label: 'Website' },
    { key: 'primary_contact', label: 'Primary contact' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const contractFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'vendor_id', label: 'Vendor', type: 'select', options: vendorOptions },
    { key: 'contract_number', label: 'Contract number' },
    { key: 'state', label: 'State', type: 'select', options: ['draft', 'active', 'expired', 'cancelled'] },
    { key: 'starts_at', label: 'Starts at (ISO)' },
    { key: 'ends_at', label: 'Ends at (ISO)' },
    { key: 'value', label: 'Value', type: 'number' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const assetFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'asset_tag', label: 'Asset tag' },
    { key: 'asset_type', label: 'Type', type: 'select', options: ['hardware', 'software', 'license', 'other'], required: true },
    { key: 'ci_id', label: 'CI', type: 'select', options: ciOptions },
    { key: 'owner_id', label: 'Owner', type: 'select', options: userOptions },
    { key: 'vendor_id', label: 'Vendor', type: 'select', options: vendorOptions },
    { key: 'contract_id', label: 'Contract', type: 'select', options: contractOptions },
    { key: 'status', label: 'Status', type: 'select', options: ['in_stock', 'assigned', 'in_repair', 'retired'] },
    { key: 'cost', label: 'Cost', type: 'number' },
    { key: 'purchased_at', label: 'Purchased at (ISO)' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const surveyFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'scale_min', label: 'Minimum rating', type: 'number', required: true },
    { key: 'scale_max', label: 'Maximum rating', type: 'number', required: true },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const windowFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'type', label: 'Type', type: 'select', options: ['maintenance', 'blackout'] },
    { key: 'service_id', label: 'Service', type: 'select', options: serviceOptions },
    { key: 'ci_id', label: 'CI', type: 'select', options: ciOptions },
    { key: 'starts_at', label: 'Starts at (ISO)', required: true },
    { key: 'ends_at', label: 'Ends at (ISO)', required: true },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const workflowFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'record_type', label: 'Record type', type: 'select', options: ['incident', 'request', 'requested_item', 'problem', 'change', 'task', 'approval', 'alert', 'outage', 'improvement', 'release'], required: true },
    { key: 'trigger', label: 'Trigger', type: 'select', options: ['on_create', 'on_update', 'on_state_change', 'on_approval', 'any'], required: true },
    { key: 'conditions', label: 'Conditions', type: 'json', helperText: 'Example: {"priority":"1"} or {"state":{"op":"changed"}}' },
    { key: 'actions', label: 'Actions', type: 'json', helperText: 'Example: [{"type":"set_fields","fields":{"state":"triage"}}]' },
    { key: 'order', label: 'Order', type: 'number', required: true },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const approvalFlowFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'record_type', label: 'Record type', type: 'select', options: ['requested_item', 'request', 'incident', 'change', 'problem'], required: true },
    { key: 'conditions', label: 'Conditions', type: 'json' },
    { key: 'stages', label: 'Stages', type: 'json', required: true, helperText: 'Example: [{"name":"Manager","approver_id":"..."},{"name":"Owner","approver_group_id":"..."}]' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const reportFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'record_type', label: 'Record type', type: 'select', options: ['incident', 'request', 'requested_item', 'problem', 'change', 'task', 'approval', 'alert', 'outage', 'asset', 'service', 'survey_response', 'improvement', 'release', 'ci'], required: true },
    { key: 'filters', label: 'Filters', type: 'json' },
    { key: 'group_by', label: 'Group by' },
    { key: 'date_field', label: 'Date field' },
    { key: 'date_bucket', label: 'Date bucket', type: 'select', options: ['day', 'week', 'month'] },
    { key: 'metrics', label: 'Metrics', type: 'list', helperText: 'Comma-separated metrics, e.g. count,open_count,avg_priority' },
    { key: 'columns', label: 'Columns', type: 'list' },
    { key: 'chart_type', label: 'Output', type: 'select', options: ['table', 'bar', 'line', 'pie'] },
    { key: 'shared', label: 'Shared', type: 'boolean' },
    { key: 'schedule', label: 'Schedule' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const integrationFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'channel', label: 'Channel', type: 'select', options: ['webhook', 'slack', 'teams', 'smtp'], required: true },
    { key: 'url', label: 'Endpoint URL', helperText: 'Required for webhook, Slack, and Teams. Masked URLs are preserved when edited.' },
    { key: 'event_types', label: 'Event types', type: 'list', helperText: 'Comma-separated patterns, e.g. incident.*,approval.*' },
    { key: 'template', label: 'Message template', type: 'textarea' },
    { key: 'to_addresses', label: 'Email recipients', type: 'list' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const inboundEmailFields: AdminField[] = [
    { key: 'mailbox', label: 'Mailbox', required: true },
    { key: 'sender', label: 'Sender', required: true },
    { key: 'subject', label: 'Subject', required: true },
    { key: 'body', label: 'Body', type: 'textarea' },
    { key: 'record_type', label: 'Record type' },
    { key: 'record_id', label: 'Record ID' },
    { key: 'parsed_fields', label: 'Parsed fields', type: 'json' }
  ]
  const discoveryFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'type', label: 'Type', type: 'select', options: ['api', 'agentless', 'import', 'cloud', 'simulation'], required: true },
    { key: 'endpoint', label: 'Endpoint' },
    { key: 'schedule', label: 'Schedule' },
    { key: 'config', label: 'Config', type: 'json', helperText: 'Examples: {"targets":[{"protocol":"tcp","host":"server","port":443}]}, {"provider":"aws","regions":["us-east-1"]}, {"simulate":true}, {"resources":[]}' },
    { key: 'credentials_ref', label: 'Credentials reference' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const changeTemplateFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'description', label: 'Description', type: 'textarea' },
    { key: 'fields', label: 'Field defaults', type: 'json', helperText: 'Change fields applied on instantiate, e.g. {"subject":"Restart app","ci_ids":[]}' },
    { key: 'risk', label: 'Risk', type: 'select', options: ['low', 'medium', 'high'] },
    { key: 'auto_approve', label: 'Auto approve', type: 'boolean' },
    { key: 'requires_cab', label: 'Requires CAB', type: 'boolean' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const cabFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'scheduled_at', label: 'Scheduled at', helperText: 'ISO datetime, e.g. 2030-01-01T10:00:00Z', required: true },
    { key: 'agenda', label: 'Agenda', type: 'textarea' },
    { key: 'status', label: 'Status', type: 'select', options: ['scheduled', 'in_progress', 'completed', 'cancelled'] },
    { key: 'notes', label: 'Notes', type: 'textarea' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const purchaseOrderFields: AdminField[] = [
    { key: 'vendor_id', label: 'Vendor ID' },
    { key: 'status', label: 'Status', type: 'select', options: ['draft', 'ordered', 'received', 'cancelled'] },
    { key: 'lines', label: 'Lines', type: 'json', helperText: 'Example: [{"name":"Laptop","quantity":2,"unit_cost":1200,"asset_type":"hardware"}]' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const stockroomFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'location', label: 'Location' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const transferOrderFields: AdminField[] = [
    { key: 'asset_id', label: 'Asset ID', required: true },
    { key: 'from_stockroom_id', label: 'From stockroom' },
    { key: 'to_stockroom_id', label: 'To stockroom' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const entitlementFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'product', label: 'Product' },
    { key: 'vendor_id', label: 'Vendor ID' },
    { key: 'contract_id', label: 'Contract ID' },
    { key: 'license_metric', label: 'License metric', type: 'select', options: ['per_device', 'per_user', 'subscription'] },
    { key: 'licenses_purchased', label: 'Purchased', type: 'number' },
    { key: 'licenses_allocated', label: 'Allocated', type: 'number' },
    { key: 'expires_at', label: 'Expires at', helperText: 'ISO date' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const knowledgeTemplateFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'body_template', label: 'Body template', type: 'textarea' },
    { key: 'category', label: 'Category' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const reconciliationRuleFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'resource_type', label: 'Resource type' },
    { key: 'ci_class', label: 'CI class' },
    { key: 'match_fields', label: 'Match fields', type: 'list', helperText: 'Fields compared against resource attributes, e.g. serial,external_id' },
    { key: 'priority', label: 'Priority', type: 'number' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const alertRuleFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'conditions', label: 'Conditions', type: 'json', helperText: 'Alert field conditions, e.g. {"severity":"info"}' },
    { key: 'action', label: 'Action', type: 'select', options: ['group', 'suppress', 'create_incident'] },
    { key: 'group_key_template', label: 'Group key template', helperText: 'e.g. {ci_id} or {dedupe_key}' },
    { key: 'auto_create_incident', label: 'Create incident', type: 'boolean' },
    { key: 'priority', label: 'Priority', type: 'number' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]
  const monitoringConnectorFields: AdminField[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'connector_type', label: 'Type', type: 'select', options: ['generic', 'prometheus', 'datadog', 'cloudwatch', 'custom'] },
    { key: 'endpoint', label: 'Endpoint' },
    { key: 'auth_secret_id', label: 'Auth secret ID' },
    { key: 'field_map', label: 'Field map', type: 'json', helperText: 'Maps alert fields to payload fields, e.g. {"title":"alertname"}' },
    { key: 'active', label: 'Active', type: 'boolean' }
  ]

  return (
    <Box sx={{ display: 'grid', gap: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <Typography variant="h5" sx={{ flexGrow: 1 }}>Administration</Typography>
        <Chip color="primary" label={`Database: ${health?.database === 'mongodb' ? 'MongoDB' : 'SQLite'}`} />
        <Chip color="secondary" variant="outlined" label={`AI: ${health?.ai_provider || 'mock'}`} />
      </Box>
      <Tabs value={tab} onChange={(_, v) => setTab(v)} variant="scrollable" scrollButtons="auto">
        <Tab label="Users" /><Tab label="Groups" /><Tab label="SLA definitions" /><Tab label="Catalog items" /><Tab label="Services" /><Tab label="Offerings" /><Tab label="Schedules" /><Tab label="Maintenance" /><Tab label="Routing" /><Tab label="Skills" /><Tab label="On-call" /><Tab label="Vendors" /><Tab label="Contracts" /><Tab label="Assets" /><Tab label="Surveys" /><Tab label="Workflows" /><Tab label="Approval flows" /><Tab label="Reports" /><Tab label="Integrations" /><Tab label="Deliveries" /><Tab label="Inbound email" /><Tab label="Discovery" /><Tab label="Discovery runs" /><Tab label="Resources" /><Tab label="Change templates" /><Tab label="CAB" /><Tab label="Purchase orders" /><Tab label="Stockrooms" /><Tab label="Transfers" /><Tab label="Entitlements" /><Tab label="KB templates" /><Tab label="Reconciliation" /><Tab label="Alert rules" /><Tab label="Connectors" /><Tab label="Service maps" /><Tab label="System" />
      </Tabs>
      {tab === 0 && <AdminCrudTable title="Users" endpoint="/users" columns={[{ key: 'name', label: 'Name' }, { key: 'email', label: 'Email' }, { key: 'roles', label: 'Roles', render: (r: any) => (r.roles || []).join(', ') }, statusColumn]} fields={userFields} defaults={{ roles: ['end_user'], group_ids: [], active: true }} />}
      {tab === 1 && <AdminCrudTable title="Groups" endpoint="/groups" columns={[{ key: 'name', label: 'Name' }, { key: 'type', label: 'Type' }, { key: 'member_ids', label: 'Members', render: (r: any) => (r.member_ids || []).length }, statusColumn]} fields={groupFields} defaults={{ type: 'assignment', member_ids: [], active: true }} />}
      {tab === 2 && <AdminCrudTable title="SLA definitions" endpoint="/sla-definitions" columns={[{ key: 'name', label: 'Name' }, { key: 'applies_to_type', label: 'Applies to' }, { key: 'priority', label: 'Priority' }, { key: 'response_minutes', label: 'Response min' }, { key: 'resolution_minutes', label: 'Resolution min' }, statusColumn]} fields={slaFields} defaults={{ applies_to_type: 'incident', priority: '3', business_hours: false, active: true }} />}
      {tab === 3 && <AdminCrudTable title="Catalog items" endpoint="/catalog" columns={[{ key: 'name', label: 'Name' }, { key: 'category', label: 'Category' }, { key: 'short_description', label: 'Description' }, statusColumn]} fields={catalogFields} defaults={{ category: 'General', variable_schema: [], active: true }} />}
      {tab === 4 && <AdminCrudTable title="Services" endpoint="/services" columns={[{ key: 'name', label: 'Name' }, { key: 'type', label: 'Type' }, { key: 'operational_status', label: 'Status' }, statusColumn]} fields={serviceFields} defaults={{ type: 'business', operational_status: 'operational', active: true }} />}
      {tab === 5 && <AdminCrudTable title="Service offerings" endpoint="/service-offerings" columns={[{ key: 'name', label: 'Name' }, { key: 'tier', label: 'Tier' }, { key: 'service_id', label: 'Service' }, statusColumn]} fields={offeringFields} defaults={{ tier: 'standard', active: true }} />}
      {tab === 6 && <AdminCrudTable title="Schedules" endpoint="/schedules" columns={[{ key: 'name', label: 'Name' }, { key: 'timezone', label: 'Timezone' }, { key: 'workdays', label: 'Workdays', render: (r: any) => (r.workdays || []).join(', ') }, { key: 'start_time', label: 'Start' }, { key: 'end_time', label: 'End' }, statusColumn]} fields={scheduleFields} defaults={{ timezone: 'UTC', workdays: '0,1,2,3,4', start_time: '09:00', end_time: '17:00', active: true }} />}
      {tab === 7 && <AdminCrudTable title="Maintenance windows" endpoint="/maintenance-windows" columns={[{ key: 'name', label: 'Name' }, { key: 'type', label: 'Type' }, { key: 'starts_at', label: 'Starts', render: (r: any) => new Date(r.starts_at).toLocaleString() }, { key: 'ends_at', label: 'Ends', render: (r: any) => new Date(r.ends_at).toLocaleString() }, statusColumn]} fields={windowFields} defaults={{ type: 'maintenance', active: true }} />}
      {tab === 8 && <AdminCrudTable title="Assignment rules" endpoint="/assignment-rules" columns={[{ key: 'name', label: 'Name' }, { key: 'record_type', label: 'Type' }, { key: 'priority', label: 'Priority' }, statusColumn]} fields={routingFields} defaults={{ record_type: 'incident', conditions: {}, priority: 100, active: true }} />}
      {tab === 9 && <AdminCrudTable title="Skills" endpoint="/skills" columns={[{ key: 'name', label: 'Name' }, { key: 'category', label: 'Category' }, { key: 'user_ids', label: 'Users', render: (r: any) => (r.user_ids || []).length }, statusColumn]} fields={skillFields} defaults={{ category: 'General', user_ids: [], group_ids: [], active: true }} />}
      {tab === 10 && <AdminCrudTable title="On-call shifts" endpoint="/shifts" columns={[{ key: 'name', label: 'Name' }, { key: 'starts_at', label: 'Starts', render: (r: any) => new Date(r.starts_at).toLocaleString() }, { key: 'ends_at', label: 'Ends', render: (r: any) => new Date(r.ends_at).toLocaleString() }, statusColumn]} fields={shiftFields} defaults={{ timezone: 'UTC', member_ids: [], rotation: 'weekly', active: true }} />}
      {tab === 11 && <AdminCrudTable title="Vendors" endpoint="/vendors" columns={[{ key: 'name', label: 'Name' }, { key: 'primary_contact', label: 'Contact' }, { key: 'website', label: 'Website' }, statusColumn]} fields={vendorFields} defaults={{ active: true }} />}
      {tab === 12 && <AdminCrudTable title="Contracts" endpoint="/contracts" columns={[{ key: 'name', label: 'Name' }, { key: 'contract_number', label: 'Number' }, { key: 'state', label: 'State', render: (r: any) => <StatusChip value={r.state} /> }, statusColumn]} fields={contractFields} defaults={{ state: 'draft', active: true }} />}
      {tab === 13 && <AdminCrudTable title="Assets" endpoint="/assets" columns={[{ key: 'name', label: 'Name' }, { key: 'asset_tag', label: 'Tag' }, { key: 'asset_type', label: 'Type' }, { key: 'status', label: 'Status', render: (r: any) => <StatusChip value={r.status} /> }, statusColumn]} fields={assetFields} defaults={{ asset_type: 'hardware', status: 'in_stock', active: true }} />}
      {tab === 14 && <AdminCrudTable title="Surveys" endpoint="/surveys" columns={[{ key: 'name', label: 'Name' }, { key: 'scale_min', label: 'Min' }, { key: 'scale_max', label: 'Max' }, statusColumn]} fields={surveyFields} defaults={{ scale_min: 1, scale_max: 5, active: true }} />}
      {tab === 15 && <AdminCrudTable title="Workflow rules" endpoint="/workflow-rules" columns={[{ key: 'name', label: 'Name' }, { key: 'record_type', label: 'Type' }, { key: 'trigger', label: 'Trigger' }, { key: 'order', label: 'Order' }, statusColumn]} fields={workflowFields} defaults={{ record_type: 'incident', trigger: 'on_update', conditions: {}, actions: [], order: 100, active: true }} />}
      {tab === 16 && <AdminCrudTable title="Approval flows" endpoint="/approval-flows" columns={[{ key: 'name', label: 'Name' }, { key: 'record_type', label: 'Type' }, { key: 'stages', label: 'Stages', render: (r: any) => (r.stages || []).length }, statusColumn]} fields={approvalFlowFields} defaults={{ record_type: 'requested_item', conditions: {}, stages: [], active: true }} />}
      {tab === 17 && <AdminCrudTable title="Reports" endpoint="/reports" columns={[{ key: 'name', label: 'Name' }, { key: 'record_type', label: 'Type' }, { key: 'group_by', label: 'Group by' }, { key: 'chart_type', label: 'Output' }, statusColumn]} fields={reportFields} defaults={{ record_type: 'incident', filters: {}, metrics: 'count', chart_type: 'table', shared: false, active: true }} />}
      {tab === 18 && <AdminCrudTable title="Integration endpoints" endpoint="/integration-endpoints" columns={[{ key: 'name', label: 'Name' }, { key: 'channel', label: 'Channel' }, { key: 'event_types', label: 'Events', render: (r: any) => (r.event_types || []).join(', ') }, statusColumn]} fields={integrationFields} defaults={{ channel: 'webhook', event_types: '', template: '{{event_type}} on {{record_type}} {{record_id}}', to_addresses: '', active: true }} />}
      {tab === 19 && <DataTable title="Integration deliveries" endpoint="/integration-deliveries" columns={[{ key: 'event_type', label: 'Event' }, { key: 'endpoint_id', label: 'Endpoint' }, { key: 'status', label: 'Status', render: (r: any) => <StatusChip value={r.status} /> }, { key: 'attempts', label: 'Attempts' }, { key: 'created_at', label: 'Created', render: (r: any) => new Date(r.created_at).toLocaleString() }]} filterFields={[{ key: 'status', label: 'Status', options: ['pending', 'delivered', 'failed', 'skipped'] }]} />}
      {tab === 20 && <AdminCrudTable title="Inbound emails" endpoint="/inbound-emails" columns={[{ key: 'sender', label: 'Sender' }, { key: 'subject', label: 'Subject' }, { key: 'status', label: 'Status', render: (r: any) => <StatusChip value={r.status} /> }, { key: 'created_at', label: 'Received', render: (r: any) => new Date(r.created_at).toLocaleString() }]} fields={inboundEmailFields} defaults={{ mailbox: 'support', parsed_fields: {} }} />}
      {tab === 21 && <AdminCrudTable title="Discovery sources" endpoint="/discovery-sources" columns={[{ key: 'name', label: 'Name' }, { key: 'type', label: 'Type' }, { key: 'last_status', label: 'Last run', render: (r: any) => r.last_status ? <StatusChip value={r.last_status} /> : '—' }, statusColumn]} fields={discoveryFields} defaults={{ type: 'simulation', config: { count: 2, prefix: 'node', promote_to_ci: true }, active: true }} extraActions={(row: any) => <Button size="small" onClick={() => runDiscovery(row)}>Run</Button>} />}
      {tab === 22 && <DataTable title="Discovery runs" endpoint="/discovery-runs" columns={[{ key: 'mode', label: 'Mode' }, { key: 'status', label: 'Status', render: (r: any) => <StatusChip value={r.status} /> }, { key: 'discovered_count', label: 'Resources' }, { key: 'errors', label: 'Errors', render: (r: any) => (r.errors || []).length }, { key: 'created_at', label: 'Started', render: (r: any) => new Date(r.created_at).toLocaleString() }]} filterFields={[{ key: 'status', label: 'Status', options: ['running', 'completed', 'failed'] }]} />}
      {tab === 23 && <DataTable title="Discovered resources" endpoint="/discovered-resources" columns={[{ key: 'name', label: 'Name' }, { key: 'resource_type', label: 'Type' }, { key: 'status', label: 'Status', render: (r: any) => <StatusChip value={r.status} /> }, { key: 'ci_id', label: 'CI' }, { key: 'last_seen_at', label: 'Last seen', render: (r: any) => r.last_seen_at ? new Date(r.last_seen_at).toLocaleString() : '—' }]} filterFields={[{ key: 'status', label: 'Status', options: ['discovered', 'up', 'down', 'promoted'] }]} />}
      {tab === 24 && <AdminCrudTable title="Change templates" endpoint="/change-templates" columns={[{ key: 'name', label: 'Name' }, { key: 'risk', label: 'Risk' }, { key: 'auto_approve', label: 'Auto approve', render: (r: any) => r.auto_approve ? 'Yes' : 'No' }, statusColumn]} fields={changeTemplateFields} defaults={{ fields: {}, risk: 'low', auto_approve: true, requires_cab: false, active: true }} />}
      {tab === 25 && <AdminCrudTable title="CAB meetings" endpoint="/cab-meetings" columns={[{ key: 'name', label: 'Name' }, { key: 'scheduled_at', label: 'Scheduled', render: (r: any) => new Date(r.scheduled_at).toLocaleString() }, { key: 'status', label: 'Status', render: (r: any) => <StatusChip value={r.status} /> }, { key: 'change_ids', label: 'Changes', render: (r: any) => (r.change_ids || []).length }, statusColumn]} fields={cabFields} defaults={{ status: 'scheduled', change_ids: [], attendee_ids: [], active: true }} />}
      {tab === 26 && <AdminCrudTable title="Purchase orders" endpoint="/purchase-orders" columns={[{ key: 'number', label: 'Number' }, { key: 'vendor_id', label: 'Vendor' }, { key: 'status', label: 'Status', render: (r: any) => <StatusChip value={r.status} /> }, { key: 'total_cost', label: 'Total', render: (r: any) => r.total_cost != null ? `$${r.total_cost}` : '—' }, statusColumn]} fields={purchaseOrderFields} defaults={{ status: 'draft', lines: [], active: true }} />}
      {tab === 27 && <AdminCrudTable title="Stockrooms" endpoint="/stockrooms" columns={[{ key: 'name', label: 'Name' }, { key: 'location', label: 'Location' }, statusColumn]} fields={stockroomFields} defaults={{ active: true }} />}
      {tab === 28 && <AdminCrudTable title="Transfer orders" endpoint="/transfer-orders" columns={[{ key: 'number', label: 'Number' }, { key: 'asset_id', label: 'Asset' }, { key: 'status', label: 'Status', render: (r: any) => <StatusChip value={r.status} /> }, statusColumn]} fields={transferOrderFields} defaults={{ active: true }} />}
      {tab === 29 && <AdminCrudTable title="Software entitlements" endpoint="/software-entitlements" columns={[{ key: 'name', label: 'Name' }, { key: 'product', label: 'Product' }, { key: 'licenses_purchased', label: 'Purchased' }, { key: 'licenses_allocated', label: 'Allocated' }, statusColumn]} fields={entitlementFields} defaults={{ license_metric: 'per_device', licenses_purchased: 0, licenses_allocated: 0, active: true }} />}
      {tab === 30 && <AdminCrudTable title="Knowledge templates" endpoint="/knowledge-templates" columns={[{ key: 'name', label: 'Name' }, { key: 'category', label: 'Category' }, statusColumn]} fields={knowledgeTemplateFields} defaults={{ category: 'General', active: true }} />}
      {tab === 31 && <AdminCrudTable title="Reconciliation rules" endpoint="/reconciliation-rules" columns={[{ key: 'name', label: 'Name' }, { key: 'resource_type', label: 'Resource type' }, { key: 'match_fields', label: 'Match fields', render: (r: any) => (r.match_fields || []).join(', ') }, { key: 'priority', label: 'Priority' }, statusColumn]} fields={reconciliationRuleFields} defaults={{ match_fields: [], priority: 100, active: true }} />}
      {tab === 32 && <AdminCrudTable title="Alert rules" endpoint="/alert-rules" columns={[{ key: 'name', label: 'Name' }, { key: 'action', label: 'Action' }, { key: 'priority', label: 'Priority' }, statusColumn]} fields={alertRuleFields} defaults={{ conditions: {}, action: 'group', priority: 100, active: true }} />}
      {tab === 33 && <AdminCrudTable title="Monitoring connectors" endpoint="/monitoring-connectors" columns={[{ key: 'name', label: 'Name' }, { key: 'connector_type', label: 'Type' }, { key: 'endpoint', label: 'Endpoint' }, statusColumn]} fields={monitoringConnectorFields} defaults={{ connector_type: 'generic', field_map: {}, active: true }} />}
      {tab === 34 && <DataTable title="Service maps" endpoint="/service-maps" columns={[{ key: 'name', label: 'Name' }, { key: 'root_ci_id', label: 'Root CI' }, { key: 'nodes', label: 'Nodes', render: (r: any) => (r.nodes || []).length }, { key: 'edges', label: 'Edges', render: (r: any) => (r.edges || []).length }, { key: 'generated_at', label: 'Generated', render: (r: any) => new Date(r.generated_at).toLocaleString() }]} />}
      {tab === 35 && <Card><CardContent>
        <Typography variant="h6">Runtime</Typography>
        <Typography>Database backend: <strong>{health?.database}</strong></Typography>
        <Typography>AI provider: <strong>{health?.ai_provider}</strong></Typography>
        <Typography>API version: <strong>{health?.version}</strong></Typography>
        <Typography color="text.secondary" sx={{ mt: 2 }}>Switch databases with DB_BACKEND=sqlite or DB_BACKEND=mongodb. The backend health endpoint is the source of truth for this indicator.</Typography>
      </CardContent></Card>}
    </Box>
  )
}
