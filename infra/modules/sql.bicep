param location string
param serverName string
param databaseName string
param adminObjectId string
param adminLogin string

resource server 'Microsoft.Sql/servers@2023-08-01' = {
  name: serverName
  location: location
  properties: {
    version: '12.0'
    minimalTlsVersion: '1.2'
    publicNetworkAccess: 'Enabled'
    administrators: {
      administratorType: 'ActiveDirectory'
      principalType: 'User'
      azureADOnlyAuthentication: true
      login: adminLogin
      sid: adminObjectId
      tenantId: tenant().tenantId
    }
  }

  // Known limitation: this admits any Azure service, not only this project.
  // Sign-in still needs an Entra identity. Private endpoints are the production answer.
  resource allowAzureServices 'firewallRules' = {
    name: 'AllowAllWindowsAzureIps'
    properties: {
      startIpAddress: '0.0.0.0'
      endIpAddress: '0.0.0.0'
    }
  }
}

resource database 'Microsoft.Sql/servers/databases@2023-08-01' = {
  parent: server
  name: databaseName
  location: location
  sku: {
    name: 'GP_S_Gen5'
    tier: 'GeneralPurpose'
    family: 'Gen5'
    capacity: 1
  }
  properties: {
    // Never remove these two lines to make a deployment pass: the database would be billed.
    useFreeLimit: true
    freeLimitExhaustionBehavior: 'AutoPause'
    minCapacity: json('0.5')
    // autoPauseDelay is not set: the free offer accepts only its default value.
    maxSizeBytes: 34359738368 // 32 GB, the free amount.
    requestedBackupStorageRedundancy: 'Local'
  }
}
