// Two accounts, so that the broad access the Functions host needs never reaches order data.
param location string
param dataStorageName string
param hostStorageName string

var secureProperties = {
  allowBlobPublicAccess: false
  allowSharedKeyAccess: false
  minimumTlsVersion: 'TLS1_2'
  supportsHttpsTrafficOnly: true
}

resource dataStorage 'Microsoft.Storage/storageAccounts@2024-01-01' = {
  name: dataStorageName
  location: location
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: secureProperties

  resource blobs 'blobServices' = {
    name: 'default'

    resource orders 'containers' = {
      name: 'orders'
    }

    resource reports 'containers' = {
      name: 'reports'
    }
  }
}

resource hostStorage 'Microsoft.Storage/storageAccounts@2024-01-01' = {
  name: hostStorageName
  location: location
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: secureProperties

  resource blobs 'blobServices' = {
    name: 'default'

    resource deployments 'containers' = {
      name: 'deployments'
    }
  }
}
