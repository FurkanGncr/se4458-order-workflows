// The scheduled report workflow. Separate from workflows.bicep, so that deploying or
// rescheduling the report never touches the order workflow and its event subscription.
param location string = resourceGroup().location
param functionAppName string
param dataStorageName string
param identityName string = 'id-logicapps'
param workspaceName string = 'log-orders'

@description('Period of one report. FIVE_MINUTES is for the demo, DAILY for production.')
@allowed(['FIVE_MINUTES', 'DAILY'])
param reportPeriod string = 'FIVE_MINUTES'

@description('Schedule of the report. It must match reportPeriod and start after the period has ended.')
param reportRecurrence object = reportPeriod == 'DAILY'
  ? { frequency: 'Day', interval: 1, startTime: '2026-01-01T00:05:00', timeZone: 'Turkey Standard Time' }
  : { frequency: 'Minute', interval: 5, startTime: '2026-01-01T00:01:00Z', timeZone: 'UTC' }

@description('Disabled by default: a run every 5 minutes keeps the database awake and uses its free allowance.')
@allowed(['Enabled', 'Disabled'])
param reportState string = 'Disabled'

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: identityName
}

resource functionApp 'Microsoft.Web/sites@2024-04-01' existing = {
  name: functionAppName
}

resource dataStorage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: dataStorageName
}

resource workspace 'Microsoft.OperationalInsights/workspaces@2025-02-01' existing = {
  name: workspaceName
}

resource reportWorkflow 'Microsoft.Logic/workflows@2019-05-01' = {
  name: 'logic-scheduled-report'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: {
    state: reportState
    definition: union(loadJsonContent('../workflows/scheduled-report.json'), {
      triggers: { Recurrence: { recurrence: reportRecurrence } }
    })
    parameters: {
      functionBaseUrl: { value: 'https://${functionApp.properties.defaultHostName}' }
      functionKey: { value: listKeys('${functionApp.id}/host/default', '2024-04-01').functionKeys.default }
      reportPeriod: { value: reportPeriod }
      reportContainerUrl: { value: '${dataStorage.properties.primaryEndpoints.blob}reports' }
      identityId: { value: identity.id }
    }
  }
}

resource reportDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  scope: reportWorkflow
  name: 'to-log-analytics'
  properties: {
    workspaceId: workspace.id
    logs: [
      {
        category: 'WorkflowRuntime'
        enabled: true
      }
    ]
  }
}

output reportWorkflowName string = reportWorkflow.name
