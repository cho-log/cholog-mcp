output "state_bucket" {
  value = aws_s3_bucket.state.id
}

output "bootstrap_state_key" {
  value = local.bootstrap_state_key
}

output "app_state_key" {
  value = local.app_state_key
}

output "deploy_role_arn" {
  value = aws_iam_role.deploy.arn
}
