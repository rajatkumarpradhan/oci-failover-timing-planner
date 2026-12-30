terraform {
  required_version = ">= 1.9.0"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = ">= 6.0.0"
    }
  }
}

provider "oci" {
  tenancy_ocid = var.tenancy_ocid
  region       = var.region
}

variable "tenancy_ocid" {
  description = "Tenancy OCID. Only needed for a real plan or apply."
  type        = string

  validation {
    condition     = startswith(var.tenancy_ocid, "ocid1.tenancy.")
    error_message = "the tenancy OCID must start with ocid1.tenancy."
  }
}

variable "region" {
  description = "Region identifier, for example ap-mumbai-1."
  type        = string
}

variable "peer_region" {
  description = "Region the protection group pairs with."
  type        = string

  validation {
    condition     = var.peer_region != var.region
    error_message = "a protection group cannot peer with its own region."
  }
}

variable "compartment_id" {
  description = "Compartment for the protection group."
  type        = string

  validation {
    condition     = startswith(var.compartment_id, "ocid1.")
    error_message = "the compartment id must look like an OCID."
  }
}

variable "group_name" {
  description = "Display name of the protection group."
  type        = string
  default     = "orders-dr"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,40}$", var.group_name))
    error_message = "the group name is lower case letters, digits and dashes."
  }
}

variable "role" {
  description = "PRIMARY or STANDBY."
  type        = string
  default     = "PRIMARY"

  validation {
    condition     = contains(["PRIMARY", "STANDBY"], var.role)
    error_message = "the role is PRIMARY or STANDBY."
  }
}

variable "log_bucket" {
  description = "Object storage bucket the group writes its logs to."
  type        = string
  default     = "dr-logs"

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{2,60}$", var.log_bucket))
    error_message = "the log bucket is lower case letters, digits and dashes."
  }
}

variable "log_namespace" {
  description = "Object storage namespace of the tenancy."
  type        = string
  default     = "axaxexample"

  validation {
    condition     = can(regex("^[a-z0-9]{1,30}$", var.log_namespace))
    error_message = "the namespace is lower case letters and digits."
  }
}

variable "member_ids" {
  description = "OCIDs of the resources the group protects."
  type        = list(string)
  default     = ["ocid1.instance.oc1.ap-mumbai-1.aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]

  validation {
    condition     = length(var.member_ids) > 0 && alltrue([for id in var.member_ids : startswith(id, "ocid1.")])
    error_message = "the group needs at least one member, and every member is an OCID."
  }
}

variable "member_type" {
  description = "Type of the protected resources."
  type        = string
  default     = "COMPUTE_INSTANCE"
}

# The group the failover plan is written against. The RTO the planner measures
# is the one this group has to deliver, so it is named here.
resource "oci_disaster_recovery_dr_protection_group" "this" {
  compartment_id = var.compartment_id
  display_name   = var.group_name

  association {
    role        = var.role
    peer_region = var.peer_region
  }

  log_location {
    bucket    = var.log_bucket
    namespace = var.log_namespace
  }

  dynamic "members" {
    for_each = var.member_ids
    content {
      member_id   = members.value
      member_type = var.member_type
    }
  }

  freeform_tags = {
    managed_by = "failover-timing-planner"
  }
}

output "group_id" {
  description = "OCID of the protection group."
  value       = oci_disaster_recovery_dr_protection_group.this.id
}

output "role" {
  description = "Role the group is created with."
  value       = var.role
}

output "member_count" {
  description = "How many resources the group protects."
  value       = length(var.member_ids)
}

output "peer_region" {
  description = "Region the group pairs with."
  value       = var.peer_region
}
