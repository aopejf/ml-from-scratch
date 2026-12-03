# Front Door gives the gates one address and moves traffic to region B when
# region A stops answering its health probe.
#
# The container apps have public ingress. Front Door Standard cannot reach an
# origin over Private Link (Premium can). In its place the gate service refuses
# any request whose X-Azure-FDID header is not this profile's id, which Front
# Door adds to every request it forwards.

resource "azurerm_cdn_frontdoor_profile" "main" {
  name                = "afd-${local.name}"
  resource_group_name = azurerm_resource_group.shared.name
  sku_name            = "Standard_AzureFrontDoor"
  tags                = local.tags
}

resource "azurerm_cdn_frontdoor_endpoint" "gate" {
  name                     = "${local.name}-${local.suffix}"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main.id
  tags                     = local.tags
}

resource "azurerm_cdn_frontdoor_origin_group" "gate" {
  name                     = "gate"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main.id

  # Front Door probes from many edge locations at once, so the origin sees
  # probes more often than this. The rehearsal's 10 seconds is an input, and
  # the drill measures the real failover time.
  health_probe {
    path                = "/healthz"
    protocol            = "Https"
    request_type        = "GET"
    interval_in_seconds = 30
  }

  # An origin counts as healthy while 3 of its last 4 probes passed.
  load_balancing {
    sample_size                 = 4
    successful_samples_required = 3
  }
}

# Priority decides who gets the traffic: all of it goes to the healthy origin
# with the lowest number. Region B only serves when region A is unhealthy.
resource "azurerm_cdn_frontdoor_origin" "region_a" {
  name                          = "region-a"
  cdn_frontdoor_origin_group_id = azurerm_cdn_frontdoor_origin_group.gate.id
  enabled                       = true
  priority                      = 1
  weight                        = 1000

  # Container Apps routes by host name, so the Host header must be the app's.
  host_name                      = module.region_a.gate_fqdn
  origin_host_header             = module.region_a.gate_fqdn
  certificate_name_check_enabled = true
}

resource "azurerm_cdn_frontdoor_origin" "region_b" {
  name                          = "region-b"
  cdn_frontdoor_origin_group_id = azurerm_cdn_frontdoor_origin_group.gate.id
  enabled                       = true
  priority                      = 2
  weight                        = 1000

  host_name                      = module.region_b.gate_fqdn
  origin_host_header             = module.region_b.gate_fqdn
  certificate_name_check_enabled = true
}

resource "azurerm_cdn_frontdoor_route" "gate" {
  name                          = "gate"
  cdn_frontdoor_endpoint_id     = azurerm_cdn_frontdoor_endpoint.gate.id
  cdn_frontdoor_origin_group_id = azurerm_cdn_frontdoor_origin_group.gate.id
  patterns_to_match             = ["/*"]
  link_to_default_domain        = true

  # Listed so the route is created after both origins exist.
  cdn_frontdoor_origin_ids = [
    azurerm_cdn_frontdoor_origin.region_a.id,
    azurerm_cdn_frontdoor_origin.region_b.id,
  ]

  # Plain HTTP is accepted only to be redirected. The origins get HTTPS.
  supported_protocols    = ["Http", "Https"]
  https_redirect_enabled = true
  forwarding_protocol    = "HttpsOnly"

  # No cache block: a gate answer must never be served from a cache.
}

# Firewall. The Standard tier has custom rules only. Microsoft's managed rule
# sets and bot rules need Premium.
resource "azurerm_cdn_frontdoor_firewall_policy" "main" {
  # Letters and digits only in this name.
  name                = "waf${var.project}${var.environment}"
  resource_group_name = azurerm_resource_group.shared.name
  sku_name            = azurerm_cdn_frontdoor_profile.main.sku_name
  enabled             = true
  mode                = "Prevention"
  tags                = local.tags

  # A site that is over the limit should see "slow down", not "forbidden".
  custom_block_response_status_code = 429

  # The gate address can be called by anyone, so each client address gets a
  # ceiling. Front Door counts per client address and per edge location.
  custom_rule {
    name     = "RateLimitPerClient"
    enabled  = true
    priority = 100
    type     = "RateLimitRule"
    action   = "Block"

    rate_limit_duration_in_minutes = 1
    rate_limit_threshold           = var.rate_limit_requests_per_minute

    # A rate limit rule needs a match condition. Every request path has a
    # slash in it, so this one matches every request.
    match_condition {
      match_variable = "RequestUri"
      operator       = "Contains"
      match_values   = ["/"]
    }
  }
}

resource "azurerm_cdn_frontdoor_security_policy" "main" {
  name                     = "waf"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main.id

  security_policies {
    firewall {
      cdn_frontdoor_firewall_policy_id = azurerm_cdn_frontdoor_firewall_policy.main.id

      association {
        patterns_to_match = ["/*"]

        domain {
          cdn_frontdoor_domain_id = azurerm_cdn_frontdoor_endpoint.gate.id
        }
      }
    }
  }
}
