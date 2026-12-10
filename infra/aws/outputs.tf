output "cloudfront_url" {
  description = "Public HTTPS URL of the React frontend served via CloudFront"
  value       = "https://${aws_cloudfront_distribution.frontend.domain_name}"
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution ID (used by GitHub Actions for cache invalidation)"
  value       = aws_cloudfront_distribution.frontend.id
}

output "frontend_bucket_name" {
  description = "Private S3 bucket hosting frontend static assets"
  value       = aws_s3_bucket.frontend.id
}

output "photos_bucket_name" {
  description = "Private S3 bucket storing original photos and thumbnails"
  value       = aws_s3_bucket.photos.id
}

output "lambda_function_name" {
  description = "Name of the S3-triggered AWS Lambda photo processor"
  value       = aws_lambda_function.photo_processor.function_name
}

output "cloudrun_oidc_role_arn" {
  description = "IAM Role ARN assumed by GCP Cloud Run via Google OIDC"
  value       = aws_iam_role.cloudrun_s3_access.arn
}
