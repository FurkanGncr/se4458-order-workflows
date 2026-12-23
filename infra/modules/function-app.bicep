param location string
param functionAppName string
param identityName string
param appInsightsName string
param dataStorageName string
param hostStorageName string
param sqlServerName string
param databaseName string

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: identityName
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: appInsightsName
}

resource dataStorage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: dataStorageName
}

resource hostStorage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = {
  name: hostStorageName
}

resource plan 'Microsoft.Web/serverfarms@2024-04-01' = {
  name: 'plan-orders'
  location: location
  kind: 'functionapp'
  sku: {
    name: 'FC1'
    tier: 'FlexConsumption'
  }
  properties: {
    reserved: true // Linux.
  }
}

resource functionApp 'Microsoft.Web/sites@2024-04-01' = {
  name: functionAppName
  location: location
  kind: 'functionapp,linux'
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      minTlsVersion: '1.2'
    }
    functionAppConfig: {
      runtime: {
        name: 'python'
        version: '3.12'
      }
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${hostStorage.properties.primaryEndpoints.blob}deployments'
          authentication: {
            type: 'UserAssignedIdentity'
            userAssignedIdentityResourceId: identity.id
          }
        }
      }
      // At most 40 requests run at once, so at most 40 database connections are in use.
      // The 1 vCore database allows 75 concurrent workers.
      // 10 instances use 2.5 of the 15 cores that a student subscription may use.
      scaleAndConcurrency: {
        instanceMemoryMB: 512
        maximumInstanceCount: 10
        triggers: {
          http: {
            perInstanceConcurrency: 4
          }
        }
      }
    }
  }

  // No secrets here: every connection uses the managed identity.
  resource settings 'config' = {
    name: 'appsettings'
    properties: {
      AzureWebJobsStorage__accountName: hostStorageName
      AzureWebJobsStorage__credential: 'managedidentity'
      AzureWebJobsStorage__clientId: identity.properties.clientId
      APPLICATIONINSIGHTS_CONNECTION_STRING: appInsights.properties.ConnectionString
      APPLICATIONINSIGHTS_AUTHENTICATION_STRING: 'Authorization=AAD;ClientId=${identity.properties.clientId}'
      AZURE_CLIENT_ID: identity.properties.clientId // Selects the identity for DefaultAzureCredential.
      ORDERS_STORAGE_ACCOUNT_URL: dataStorage.properties.primaryEndpoints.blob
      SQL_CONNECTION_STRING: 'Server=tcp:${sqlServerName}${environment().suffixes.sqlServerHostname},1433;Database=${databaseName};Authentication=ActiveDirectoryMSI;UID=${identity.properties.clientId};Encrypt=yes;'
    }
  }
}
