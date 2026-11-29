output "caller_identity" {
  description = "AWS account, user ID and ARN of the identity Terraform is running as."
  value       = data.aws_caller_identity.caller_identity
}

output "region" {
  description = "AWS region where the resources are deployed."
  value       = data.aws_region.region.region
}

output "gatekeeper_function_name" {
  description = "Name of the gatekeeper Lambda function, useful to find its logs in CloudWatch."
  value       = aws_lambda_function.lambda_function_gatekeeper.function_name
}

output "dispatcher_function_name" {
  description = "Name of the dispatcher Lambda function, useful to find its logs in CloudWatch."
  value       = aws_lambda_function.lambda_function_dispatcher.function_name
}

output "tool_function_names" {
  description = "Names of the Lambda functions behind the agent's tools, useful to find their logs in CloudWatch."
  value = {
    read_invoice     = aws_lambda_function.lambda_function_read_invoice.function_name
    find_open_orders = aws_lambda_function.lambda_function_find_open_orders.function_name
    propose_match    = aws_lambda_function.lambda_function_propose_match.function_name
  }
}

output "decision_function_name" {
  description = "Name of the decision Lambda function, useful to find its logs in CloudWatch."
  value       = aws_lambda_function.lambda_function_decision.function_name
}

output "review_notifier_function_name" {
  description = "Name of the review notifier Lambda function, useful to find its logs in CloudWatch."
  value       = aws_lambda_function.lambda_function_review_notifier.function_name
}

output "invoice_events_bus_name" {
  description = "Name of the EventBridge bus that routes every invoice change."
  value       = aws_cloudwatch_event_bus.cloudwatch_event_bus_invoice_events.name
}

output "failed_events_queue_url" {
  description = "URL of the SQS queue that keeps the events that could not be delivered or processed."
  value       = aws_sqs_queue.sqs_queue_failed_events.url
}

output "orders_page_url" {
  description = "URL of the orders page."
  value       = local.orders_page_url
}

output "orders_api_url" {
  description = "Base URL of the HTTP API that serves the orders page."
  value       = aws_apigatewayv2_api.apigatewayv2_api_orders.api_endpoint
}

output "orders_api_function_name" {
  description = "Name of the orders API Lambda function, useful to find its logs in CloudWatch."
  value       = aws_lambda_function.lambda_function_orders_api.function_name
}

output "cognito_user_pool_id" {
  description = "ID of the Cognito user pool, needed to create the users of the orders page."
  value       = aws_cognito_user_pool.cognito_user_pool.id
}

output "orders_page_config_parameter_name" {
  description = "SSM parameter the site build reads to write the orders page config.js."
  value       = aws_ssm_parameter.ssm_parameter_orders_page_config.name
}

output "create_order_function_name" {
  description = "Name of the Lambda function that creates purchase orders, useful to find its logs in CloudWatch."
  value       = aws_lambda_function.lambda_function_create_order.function_name
}

output "invoice_xml_function_name" {
  description = "Name of the Lambda function that serves matched invoice XML files, useful to find its logs in CloudWatch."
  value       = aws_lambda_function.lambda_function_invoice_xml.function_name
}

output "alarms_topic_arn" {
  description = "ARN of the SNS topic that receives every CloudWatch alarm notification."
  value       = aws_sns_topic.sns_topic_alarms.arn
}
