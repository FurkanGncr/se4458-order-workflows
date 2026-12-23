// Personal values are read from the environment, so this file is safe to commit.
// scripts/deploy-infra.sh sets both variables from the signed-in az CLI user.
using 'main.bicep'

param adminObjectId = readEnvironmentVariable('ADMIN_OBJECT_ID')
param adminLogin = readEnvironmentVariable('ADMIN_LOGIN')
