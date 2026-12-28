# Queue and capacity headroom: when memory is full, processing stops too (Slack Job Queue)
- Sources:
  1. Slack Engineering, "Scaling Slack's Job Queue", https://slack.engineering/scaling-slacks-job-queue/, read 2026-12-26 (up to the production rollout and double writes; the rest not). Date according to the page header 2017-12-06 (confirmed by the reviewer).
  2. GitHub, "October 21 post-incident analysis" (2018-10-30), https://github.blog/news-insights/company-news/oct21-post-incident-analysis/, read 2026-12-26: catch-up time as a curve, not a straight line; additional replicas as capacity.
  3. Amazon Builders' Library, "Timeouts, retries, and backoff with jitter" (2019-12-05): retries prolong overload. Read 2026-12-26, only for the feedback point.
- Problem: A queue on Redis (memory only) fills up because jobs are processed more slowly than they are created. Then nothing more can be enqueued, and dequeuing itself needs free memory. Even after the cause is fixed, the system stays blocked.
- Core idea (own words):
  - Slack's system: 1.4 billion jobs on the busiest days, peak of 33,000 jobs/s; every message, push notification, URL preview, reminder and billing run goes through it.
  - Outage: Contention in the database slowed the jobs down, Redis reached its memory limit; enqueuing failed (everything that depended on jobs broke); dequeuing required free memory, so the backlog remained even after the database was repaired. It took costly manual intervention.
  - Further feedback loops: More workers increase polling and with it the load on the overloaded Redis; the cost of dequeuing grew with the length of the queue (choice of data structure).
  - Decision: no rebuild in one go, but Kafka (on disk, 16 brokers, 32 partitions per topic, replication 3, retention 2 days) in front of Redis as a buffer. The Kafkagate service accepts jobs over HTTP and writes them, with acknowledgement from the leader only (deliberately availability over consistency, small risk of lost jobs). JQRelay moves jobs from Kafka to Redis, only moves on once Redis has written (offset), keeps retrying endlessly during Redis faults, and respects rate limits from Consul.
  - Capacity in concrete terms: load test at the expected production rate, to size Kafka so that failing brokers, leader changes and administrative operations as well as growth have room. Failure tests: stop brokers hard and gracefully, two in one zone, all three (unclean leader), restart. Migration with double writes and shadow operation (JQRelay discarded all jobs at first) plus counting at every stage.
  - GitHub counterpart (source 2): catch-up time after a backlog is not a straight line; it grew because of daytime load, and only additional read replicas helped. Amazon (source 3): retries keep the load high even after the cause is gone.
- Decision rule: if a queue lives only in memory, then (a) set a memory limit with headroom for dequeuing and alert on the fill level, (b) put a buffer on disk in front, (c) decouple worker scaling from queue load, (d) determine capacity with load tests and failure cases, not from averages.
- When not to use: A few jobs per minute: a database table or pg-boss is enough; Kafka brings operational effort (Slack runs 16 brokers). Slack's numbers and Kafka version (0.10.1.2) are outdated or specific: unverified whether the architecture is still like this today. The loss risk of leader-only acknowledgement is not acceptable for payment jobs.
- Check in your own code:
  1. Where do jobs live (Redis, table, service)? Does the storage have a limit (`maxmemory`, disk size), and is there an alert at e.g. 70%? (`rg -n -i 'maxmemory|queue|bull|pg-boss|redis' .`) ok / gap / unclear
  2. Can jobs still be dequeued when memory is full? Test with artificially full memory on a test instance.
  3. Is there idempotency per job and an upper limit for retries (duplicates on restart)? See `idempotency.md`.
  4. Are there load or failure tests of the queue (let brokers/workers fail), with a recorded result?
  5. How is the catch-up time after a backlog estimated (rate measured, daily peak included)?

## Addition 2026-12-27: Priority between queues (urgent versus normal)
- Sources (read 2026-12-27, in part): RabbitMQ, Priority Queues https://www.rabbitmq.com/docs/priority ; Sidekiq, Advanced Options https://github.com/sidekiq/sidekiq/wiki/Advanced-Options ; Amazon SQS, Fair Queues https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-fair-queues.html
- Core idea: A password reset must not wait behind 50,000 export jobs (invented example). Four ways:

| Way | Effect | Catch |
|---|---|---|
| Separate queue **with its own workers** | Urgent work always has room | Workers are sometimes idle |
| Weights (Sidekiq: weight 2 is checked twice as often) | both make progress | long jobs still occupy all slots |
| Strict order | Urgent work always first | Normal work starves under constant load (own conclusion) |
| Priority number within one queue (RabbitMQ) | fine-grained | nothing can overtake messages that were already fetched (prefetch); RabbitMQ advises few levels and often separate queues |

- Priority does not solve the problem of **one noisy tenant**. During a backlog, SQS Fair Queues favor the other tenants if the tenant ID is sent as `MessageGroupId`. That is not an upper limit per tenant.
- Decision rule: Two queues are usually enough: `urgent` (short, a person is waiting) with reserved workers, `normal` for the rest. Sort by **allowed waiting time**, not by importance. Otherwise everything ends up in `urgent` over time. Alert on the **age of the oldest job** per queue (own conclusion). Long jobs never belong in `urgent`, split them into pieces instead.
- When not to use: If all jobs finish in seconds and a backlog never forms. Priority does not replace capacity.
- Check in your own code:
```zsh
print -- '# 1 Which queues and priorities exist?'
rg -n -i 'priority *[:=]|x-max-priority|queue(_name|s)? *[:=]|MessageGroupId|new Queue\b' -g '!node_modules' -g '!*.lock' .
print -- '# 2 Do urgent jobs have their own workers?'
rg -n -i 'concurrency|prefetch|sidekiq .*-q|celery .*-Q|new Worker\b' -g '!node_modules' .
print -- '# 3 Age of the oldest job measured?'
rg -n -i 'oldest|ApproximateAgeOfOldestMessage|queue.*latency' -g '!node_modules' .
```
  Local experiment: fill the workers with long normal jobs, enqueue one urgent job, measure the waiting time. Then the reverse: constant load on `urgent`, does `normal` still make progress?
- Not verified: this experiment is not in the repo as a test. Retry and dead letter are covered in [background-jobs-retry-poison-dlq-idempotency](background-jobs-retry-poison-dlq-idempotency.md).
