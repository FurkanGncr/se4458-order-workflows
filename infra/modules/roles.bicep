// Least privilege: every role is assigned at the narrowest scope that works.
param dataStorageName string
param hostStorageName string
param appInsightsName string
param functionIdentityName string
param logicAppIdentityName string
param adminObjectId string

// Built-in role definition IDs, the same in every Azure tenant.
var roleIds = {
  blobDataReader: '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1'
  blobDataContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
  blobDataOwner: 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'
  tableDataContributor: '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3'
  monitoringMetricsPublisher: '3913510d-42f4-4e42-8a64-420c390055eb'
  eventSubscriptionContributor: '428e0ff0-5e57-4d9c-a221-2c70d0e0a443'
}

resource functionIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: functionIdentityName
}

resource logicAppIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: logicAppIdentityName
}

resource dataStorage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: dataStorageName

  resource blobs 'blobServices' existing = {
    name: 'default'

    resource orders 'containers' existing = {
      name: 'orders'
    }

    resource reports 'containers' existing = {
      name: 'reports'
    }
  }
}

resource hostStorage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: hostStorageName
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: appInsightsName
}

// --- Function App identity ---

resource functionReadsOrders 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: dataStorage::blobs::orders
  name: guid(dataStorage::blobs::orders.id, functionIdentityName, roleIds.blobDataReader)
  properties: {
    principalId: functionIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleIds.blobDataReader)
  }
}

// The Functions host needs both roles: blobs for its state and package, tables for diagnostics.
resource functionHostRoles 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for roleId in [roleIds.blobDataOwner, roleIds.tableDataContributor]: {
    scope: hostStorage
    name: guid(hostStorage.id, functionIdentityName, roleId)
    properties: {
      principalId: functionIdentity.properties.principalId
      principalType: 'ServicePrincipal'
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleId)
    }
  }
]

resource functionSendsTelemetry 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: appInsights
  name: guid(appInsights.id, functionIdentityName, roleIds.monitoringMetricsPublisher)
  properties: {
    principalId: functionIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleIds.monitoringMetricsPublisher)
  }
}

// --- Logic App identity ---

resource logicAppWritesReports 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: dataStorage::blobs::reports
  name: guid(dataStorage::blobs::reports.id, logicAppIdentityName, roleIds.blobDataContributor)
  properties: {
    principalId: logicAppIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleIds.blobDataContributor)
  }
}

resource logicAppSubscribesToEvents 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: dataStorage
  name: guid(dataStorage.id, logicAppIdentityName, roleIds.eventSubscriptionContributor)
  properties: {
    principalId: logicAppIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleIds.eventSubscriptionContributor)
  }
}

// --- Developer ---

resource developerUsesTestData 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: dataStorage
  name: guid(dataStorage.id, adminObjectId, roleIds.blobDataContributor)
  properties: {
    principalId: adminObjectId
    principalType: 'User'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleIds.blobDataContributor)
  }
}
