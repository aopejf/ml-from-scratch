# Example values only. Copy this file to a name ending in .auto.tfvars (git
# ignores it) and replace every value below with your own.

# Where budget and outage alerts are sent.
alert_email = "alerts@example.com"

# The GitHub repository and environment allowed to sign in to Azure.
github_repository  = "example-org/example-repo"
github_environment = "test"

# Everything below has a default. Shown here so the choices are easy to find.
region_a = "eastus2"
region_b = "centralus"

gate_image        = "opengate/gate:latest"
gate_min_replicas = 0

monthly_budget = 200
