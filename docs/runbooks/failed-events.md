# Runbook: failed events and alarms

Every alarm sends an email through the `tally-alarms` SNS topic twice: once when it enters **ALARM** and again when it returns to **OK**. Each alarm description links back to this page.

The email subscription has to be confirmed before any notification is delivered. After the first apply, open the confirmation email AWS sends to `alarm_email` and click the link. Until then, `terraform output alarms_topic_arn` exists, but nobody is notified.

## What each alarm means

| Alarm | Fires when | What it usually means | First step |
| --- | --- | --- | --- |
| `tally-failed-events-visible` | At least one message is in `tally-failed-events` (checked each minute) | An invoice stopped at some stage after its retries ran out. It will not move forward on its own. | [Inspect the queue](#inspect-the-queue) |
| `tally-failed-events-age` | The oldest message has been waiting more than 1 hour | A failure was not handled. Messages expire after 14 days, and the invoice is lost with them. | Inspect and redrive today |
| `tally-<function>-errors` | A Lambda function returned an error in the last minute | Look at that function's log group, `/aws/lambda/tally-<function>`. See the note below this table. | Check the logs, then the queue |
| `tally-invoices-stream-pipe-failed` | The pipe could not publish a stream record to `tally-invoice-events` | Bus or permission problem. After 3 retries the record's batch is sent to the queue. | Check the pipe's CloudWatch metrics and the queue |
| `tally-<rule>-rule-failed-invocations` | A rule (`new-invoice`, `match-proposed`, `needs-review`) could not invoke its Lambda | Throttling, a missing permission, or a deleted function. After 3 retries the event is sent to the queue. | Check the Lambda permission and the queue |
| `tally-orders-api-5xx` | The orders HTTP API returned a server error | `orders-api`, `create-order` or `invoice-xml` failed or timed out. The page user saw an error. | Check the access log `/aws/apigateway/tally-orders-api` and the function errors alarm |

**Errors alarms on async functions.** `dispatcher`, `decision` and `review-notifier` are invoked asynchronously and retried up to 2 more times. Their errors alarm fires on the first failed attempt, even if a retry later succeeds. When the errors alarm fires and the queue alarm does not, a retry recovered and nothing is stuck. When the queue alarm fires as well, the event is waiting in the queue.

**Errors alarms on the agent tools.** `read-invoice`, `find-open-orders` and `propose-match` are called by the agent through the gateway. When one of them fails, the agent run usually fails too, and the dispatcher error and queue message follow.

## Inspect the queue

Get the queue URL:

```sh
terraform output -raw failed_events_queue_url
```

See how many messages are waiting:

```sh
aws sqs get-queue-attributes \
  --queue-url "$QUEUE_URL" \
  --attribute-names ApproximateNumberOfMessages ApproximateAgeOfOldestMessage
```

Read messages without removing them. A received message is hidden for the visibility timeout and then becomes visible again. Nothing is deleted until you run `delete-message`.

```sh
aws sqs receive-message \
  --queue-url "$QUEUE_URL" \
  --max-number-of-messages 10 \
  --visibility-timeout 30 \
  --message-attribute-names All \
  --attribute-names All
```

### Tell where a message came from

The body and attributes depend on which component put the message in the queue.

| Source | How to recognize it | Where the invoice is |
| --- | --- | --- |
| **Lambda on-failure destination** (`dispatcher`, `decision`, `review-notifier`) | JSON body with `requestContext.condition` (for example `RetriesExhausted`), `requestContext.functionArn`, `requestPayload` and `responsePayload` | `requestPayload` is the exact event the function received. `responsePayload.errorMessage` says why it failed. |
| **EventBridge rule dead-letter queue** | Message attributes `RULE_ARN`, `TARGET_ARN`, `ERROR_CODE` and `ERROR_MESSAGE` | The body is the event that could not be delivered. The invoice UUID is in `detail.dynamodb.NewImage.uuid.S`. |
| **Pipe dead-letter queue** (`tally-invoices-stream`) | Body describes a failed stream batch (shard and sequence numbers), not the invoice itself | Read the record from the stream with the sequence numbers. Stream records are kept for only 24 hours. After that, find the invoice by time in the `tally-invoices` table. |

The invoice UUID identifies the invoice. Check its current status before you redrive anything:

```sh
aws dynamodb get-item --table-name tally-invoices \
  --key '{"uuid": {"S": "<invoice uuid>"}}' \
  --projection-expression "#u, #s" \
  --expression-attribute-names '{"#u": "uuid", "#s": "status"}'
```

If the invoice has already moved past the failed stage (for example, it is `matched`, or it is in `needs_review` and the reviewer has the email), delete the message without redriving it.

## Redrive a message

The queue is not the dead-letter queue of another SQS queue, so the SQS console's "Start DLQ redrive" does not apply. Redrive a message by invoking the target function again with the payload it expects. Then delete the message.

Fix the cause first: deploy the code fix, restore the permission, or wait for the throttling or outage to end. Otherwise the redrive fails again and returns the event to the queue.

### From a Lambda on-failure destination

Save `requestPayload` from the message body to `payload.json` (with `jq '.requestPayload'`, for example). Invoke the same function asynchronously, so it gets its normal retries and on-failure destination:

```sh
aws lambda invoke \
  --function-name tally-dispatcher \
  --invocation-type Event \
  --cli-binary-format raw-in-base64-out \
  --payload file://payload.json \
  response.json
```

Use the function from `requestContext.functionArn`: `tally-dispatcher`, `tally-decision` or `tally-review-notifier`.

### From an EventBridge rule dead-letter queue

The rule's input transformer never ran, so build the input the target expects from the event in the body:

| Rule | Target | Payload |
| --- | --- | --- |
| `tally-new-invoice` | `tally-dispatcher` | `{"Records": [<event.detail>]}` |
| `tally-match-proposed` | `tally-decision` | `{"Records": [<event.detail>]}` |
| `tally-needs-review` | `tally-review-notifier` | `{"invoice_uuid": "<event.detail.dynamodb.NewImage.uuid.S>"}` |

For example, for the first two rules use `jq '{Records: [.detail]}' body.json > payload.json`. Then invoke the function as shown above.

### From the pipe dead-letter queue

1. Within 24 hours of the failure, read the record with `aws dynamodbstreams get-shard-iterator`, using `--shard-iterator-type AT_SEQUENCE_NUMBER` and the sequence number from the message, followed by `get-records`.
2. Find the invoice's current status. The record's `NewImage.status` is the status the event was meant to deliver.
3. Invoke the Lambda the rule would have invoked for that status (`received` → dispatcher, `match_proposed` → decision, `needs_review` → review-notifier), with the payload from the table above. Put the stream record in place of `<event.detail>`.

After 24 hours the record is gone. Find invoices that are stuck in `received` or `match_proposed` in the orders page or the table, and redrive each one as above, using a stream-record-shaped payload built from the item.

### Delete the message

Delete it only after the redrive succeeded and the invoice has moved to its next status:

```sh
aws sqs delete-message --queue-url "$QUEUE_URL" --receipt-handle "<ReceiptHandle>"
```

`tally-failed-events-visible` returns to **OK** within about a minute after the queue is empty.

## When there are many messages

If the queue fills quickly, a dependency is down: Bedrock, AgentCore, SES, or a bad deploy. Do not redrive one message at a time.

1. Check the per-function errors alarms and logs to find the stage that is failing.
2. Fix it, or roll back the last deploy.
3. Redrive a single message and confirm that it succeeds.
4. Redrive the rest.

Messages wait 14 days, so there is time to fix the cause before you redrive.
