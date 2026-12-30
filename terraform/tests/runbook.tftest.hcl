# The provider is mocked, so the plan runs without credentials or a tenancy.
mock_provider "oci" {}

variables {
  tenancy_ocid   = "ocid1.tenancy.oc1..aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  region         = "ap-mumbai-1"
  peer_region    = "ap-hyderabad-1"
  compartment_id = "ocid1.compartment.oc1..aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
}

run "plans_a_primary_protection_group" {
  command = plan

  assert {
    condition     = oci_disaster_recovery_dr_protection_group.this.display_name == "orders-dr"
    error_message = "the group keeps the default name."
  }

  assert {
    condition     = output.role == "PRIMARY"
    error_message = "the default role is primary."
  }

  assert {
    condition     = output.member_count == 1
    error_message = "the default group protects one member."
  }

  assert {
    condition     = output.peer_region == "ap-hyderabad-1"
    error_message = "the peer region is carried through."
  }
}

run "a_standby_group_with_two_members" {
  command = plan

  variables {
    role = "STANDBY"
    member_ids = [
      "ocid1.instance.oc1.ap-mumbai-1.aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "ocid1.instance.oc1.ap-mumbai-1.bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    ]
  }

  assert {
    condition     = output.role == "STANDBY"
    error_message = "the role is carried through."
  }

  assert {
    condition     = output.member_count == 2
    error_message = "two members are protected."
  }
}

run "a_group_name_with_capitals_is_refused" {
  command = plan

  variables {
    group_name = "Orders-DR"
  }

  expect_failures = [var.group_name]
}

run "an_unknown_role_is_refused" {
  command = plan

  variables {
    role = "SECONDARY"
  }

  expect_failures = [var.role]
}

run "a_bucket_name_with_a_capital_is_refused" {
  command = plan

  variables {
    log_bucket = "DR-Logs"
  }

  expect_failures = [var.log_bucket]
}

run "an_empty_member_list_is_refused" {
  command = plan

  variables {
    member_ids = []
  }

  expect_failures = [var.member_ids]
}

run "a_member_that_is_not_an_ocid_is_refused" {
  command = plan

  variables {
    member_ids = ["orders-instance"]
  }

  expect_failures = [var.member_ids]
}

run "a_group_peering_with_its_own_region_is_refused" {
  command = plan

  variables {
    peer_region = "ap-mumbai-1"
  }

  expect_failures = [var.peer_region]
}

run "a_compartment_that_is_not_an_ocid_is_refused" {
  command = plan

  variables {
    compartment_id = "dr"
  }

  expect_failures = [var.compartment_id]
}
