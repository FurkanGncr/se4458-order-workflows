// The Logic App workflows. Deployed after main.bicep and the functions, because the
// trigger subscribes to events immediately and the first file may arrive at once.
param location string = resourceGroup().location
param functionAppName string
param dataStorageName string
param identityName string = 'id-logicapps'
param workspaceName string = 'log-orders'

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

var eventGridApiId = subscriptionResourceId('Microsoft.Web/locations/managedApis', location, 'azureeventgrid')

// "Alternative" selects managed identity instead of a signed-in user. The Bicep type does not
// know these documented properties, so its warnings are turned off here:
// https://learn.microsoft.com/azure/logic-apps/authenticate-with-managed-identity
#disable-diagnostics BCP037 BCP187
resource eventGridConnection 'Microsoft.Web/connections@2016-06-01' = {
  name: 'azureeventgrid'
  location: location
  kind: 'V1'
  properties: {
    displayName: 'Event Grid (managed identity)'
    api: { id: eventGridApiId }
    parameterValueType: 'Alternative'
    alternativeParameterValues: {}
  }
}
#restore-diagnostics BCP037 BCP187

resource orderWorkflow 'Microsoft.Logic/workflows@2019-05-01' = {
  name: 'logic-order-processing'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: {
    state: 'Enabled'
    definition: loadJsonContent('../workflows/order-processing.json')
    parameters: {
      '$connections': {
        value: {
          azureeventgrid: {
            id: eventGridApiId
            connectionId: eventGridConnection.id
            connectionName: eventGridConnection.name
            connectionProperties: {
              authentication: {
                type: 'ManagedServiceIdentity'
                identity: identity.id
              }
            }
          }
        }
      }
      functionBaseUrl: { value: 'https://${functionApp.properties.defaultHostName}' }
      // Read inside Azure during the deployment. It never reaches this computer, and the
      // workflow stores it in a SecureString parameter.
      functionKey: { value: listKeys('${functionApp.id}/host/default', '2024-04-01').functionKeys.default }
      subscriptionId: { value: subscription().subscriptionId }
      storageAccountId: { value: dataStorage.id }
    }
  }
}

resource diagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  scope: orderWorkflow
  name: 'to-log-analytics'
  properties: {
    workspaceId: workspace.id
    // Rows arrive in the shared table AzureDiagnostics. Asking for 'Dedicated' had no effect.
    logs: [
      {
        category: 'WorkflowRuntime'
        enabled: true
      }
    ]
  }
}

output orderWorkflowName string = orderWorkflow.name
