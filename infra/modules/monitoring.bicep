param location string
param appInsightsName string

resource workspace 'Microsoft.OperationalInsights/workspaces@2025-02-01' = {
  name: 'log-orders'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    // 0.1 GB a day is about 3 GB a month, below the 5 GB free allowance.
    workspaceCapping: { dailyQuotaGb: json('0.1') }
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: appInsightsName
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: workspace.id
    DisableLocalAuth: true // Telemetry is accepted only with a managed identity.
  }
}
