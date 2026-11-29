mock_provider "google" {}

variables {
  project_id              = "contract-project"
  region                  = "europe-west1"
  image                   = "europe-west1-docker.pkg.dev/contract-project/market-scanner/momentum-admin-api@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  database_secret_version = "1"
  ca_secret_version       = "1"
  invoker_members         = ["user:ops@example.com"]
}

run "private_single_connection_service" {
  command = plan
  assert {
    condition     = !google_cloud_run_v2_service.admin.invoker_iam_disabled
    error_message = "Cloud Run IAM must verify every operator."
  }
  assert {
    condition     = google_cloud_run_v2_service.admin.template[0].scaling[0].max_instance_count == 1 && google_cloud_run_v2_service.admin.template[0].scaling[0].min_instance_count == 0
    error_message = "One instance at most, scaled to zero: the role has one connection."
  }
  assert {
    condition     = length(google_secret_manager_secret_iam_member.admin) == 2
    error_message = "The admin API only needs its database URL and the CA."
  }
  assert {
    condition     = length(google_cloud_run_v2_service_iam_member.invoker) == 1
    error_message = "Only listed operators may review suggestions."
  }
  assert {
    condition     = google_cloud_run_v2_service.admin.deletion_protection
    error_message = "Protect the service from accidental deletion."
  }
}

run "no_public_invoker" {
  command = plan
  variables {
    invoker_members = ["allUsers"]
  }
  expect_failures = [var.invoker_members]
}

run "no_service_account_invoker" {
  command = plan
  variables {
    invoker_members = ["serviceAccount:bot@contract-project.iam.gserviceaccount.com"]
  }
  expect_failures = [var.invoker_members]
}

run "at_least_one_operator" {
  command = plan
  variables {
    invoker_members = []
  }
  expect_failures = [var.invoker_members]
}
