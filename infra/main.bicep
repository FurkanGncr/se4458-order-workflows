// Everything except the Logic App workflows, in one resource group.
// Subscription scope, so that what-if can run before the resource group exists.
targetScope = 'subscription'

@description('Region for every resource (README, assumption 20).')
param location string = 'francecentral'

param resourceGroupName string = 'rg-order-workflows'

@description('Object ID of the developer: SQL administrator and blob access for testing.')
param adminObjectId string

@description('Sign-in name of the developer, shown as the SQL administrator.')
param adminLogin string

// Globally unique, and the same on every deployment.
var suffix = uniqueString(subscription().id, resourceGroupName)
var dataStorageName = 'stdata${suffix}'
var hostStorageName = 'sthost${suffix}'
var functionIdentityName = 'id-functions'
var logicAppIdentityName = 'id-logicapps'
var appInsightsName = 'appi-orders'
var sqlServerName = 'sql-orders-${suffix}'
var databaseName = 'orders'

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: resourceGroupName
  location: location
}

module identities 'modules/identities.bicep' = {
  scope: rg
  params: {
    location: location
    functionIdentityName: functionIdentityName
    logicAppIdentityName: logicAppIdentityName
  }
}

module monitoring 'modules/monitoring.bicep' = {
  scope: rg
  params: {
    location: location
    appInsightsName: appInsightsName
  }
}

module storage 'modules/storage.bicep' = {
  scope: rg
  params: {
    location: location
    dataStorageName: dataStorageName
    hostStorageName: hostStorageName
  }
}

module sql 'modules/sql.bicep' = {
  scope: rg
  params: {
    location: location
    serverName: sqlServerName
    databaseName: databaseName
    adminObjectId: adminObjectId
    adminLogin: adminLogin
  }
}

module roles 'modules/roles.bicep' = {
  scope: rg
  params: {
    dataStorageName: dataStorageName
    hostStorageName: hostStorageName
    appInsightsName: appInsightsName
    functionIdentityName: functionIdentityName
    logicAppIdentityName: logicAppIdentityName
    adminObjectId: adminObjectId
  }
  dependsOn: [identities, monitoring, storage]
}

module functionApp 'modules/function-app.bicep' = {
  scope: rg
  params: {
    location: location
    functionAppName: 'func-orders-${suffix}'
    identityName: functionIdentityName
    appInsightsName: appInsightsName
    dataStorageName: dataStorageName
    hostStorageName: hostStorageName
    sqlServerName: sqlServerName
    databaseName: databaseName
  }
  dependsOn: [roles, sql] // The app needs its roles when it starts.
}

output resourceGroupName string = rg.name
output functionAppName string = 'func-orders-${suffix}'
output functionIdentityName string = functionIdentityName
output dataStorageName string = dataStorageName
output sqlServerName string = sqlServerName
output databaseName string = databaseName
output appInsightsName string = appInsightsName
