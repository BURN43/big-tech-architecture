# Decoupling services with an event log (Kafka)
- Sources:
  1. LinkedIn, "Running Kafka At Scale" (Todd Palino, 2015-03-20), https://engineering.linkedin.com/kafka/running-kafka-scale, read on 2026-12-26. Numbers as of 2015.
  2. Cloudflare, "Using Apache Kafka to process 1 trillion messages" (Matt Boyle, 2022-07-19), https://blog.cloudflare.com/using-apache-kafka-to-process-1-trillion-messages/, read on 2026-12-28.
  3. Apache Kafka, "Design" 4.1 (section Message Delivery Semantics) https://kafka.apache.org/41/design/design/ and "Introduction" https://kafka.apache.org/intro/, read on 2026-12-28.
- Problem: Many systems need the same data (search, warehouse, mail, fraud detection). Direct calls couple them, and one outage drags the others down.
- Core idea: Kafka is an append-only log. Messages live in topics, which are split into partitions (lanes). They stay there after being read until the configured retention period expires. Many consumers read independently and can start again from the beginning.
- **Order exists only per partition.** The same key lands in the same partition. So use the customer or order number as the key if order matters.
- **More partitions, more parallelism:** Within a consumer group, exactly one consumer reads a partition. The eleventh consumer on ten partitions does nothing.
- **What matters is when the position is saved:**

| Order in the consumer | On a crash | Suits |
|---|---|---|
| Save the position, then work | message lost (at most once) | measurements where a gap does not matter |
| Work, then save the position | message arrives twice (at least once, the default) | almost everything, the consumer must tolerate duplicates |
| Save the position together with the result | neither lost nor applied twice | money, stock levels |

- **Broken message and fixed order (own conclusion):** A dead letter topic lets the later messages of the same key overtake the broken one. That is fine for independent messages (mail, statistics). If the order matters (account movements, status changes), either stop the partition and raise an alert, or set aside the broken message **and all later ones with the same key** and replay them in order. The other keys keep running.
- Cloudflare's experience: One message type per topic with a fixed schema (Protobuf) prevents one team from breaking another; the price is many topics. Capacity is calculated before launch. Any backlog ("lag") automatically triggers an alert per topic.
- LinkedIn's experience: Four kinds of messages in separate clusters. More stages mean more places where something gets lost. That is why an audit tool counts whether everything arrives.
- Rule: Kafka pays off when several independent consumers need the same events or when you must be able to replay later. Send events only after the database commit, see [saga-and-outbox](saga-and-outbox.md).
- When not to use: A few jobs with one consumer (mail, PDF, webhook retry): Redis/BullMQ or a Postgres queue is enough. Kafka brings operational effort.

**Check in your own code**
```zsh
print -- '# 1 What is in use, and how many consumer groups?'
rg -n -i 'kafkajs|confluent[-_]kafka|aiokafka|kafka-python|kafka-go|franz-go|kafkalistener|kafkatemplate|redpanda|group\.?_?id' -g '!*.lock' -g '!package-lock.json' .
print -- '# 2 When is the position saved? Automatic means: read the code'
rg -n -i 'enable\.?_?auto\.?_?commit|autoCommit|commitOffsets|commit_?(sync|async)|commitMessages|\backnowledge\(|\.commit\(' .
print -- '# 3 Key set? (send without key: no order per customer)'
rg -n -A 6 'producer\.(send|produce)\(' .
print -- '# 4 Storage for undeliverable messages, backlog alert'
rg -n -i 'dead.?letter|\bdlq\b|consumer.?lag|kafka_consumergroup_lag' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| At least two independent consumers or a need to replay | | search 1 | otherwise a simple queue |
| Position saved only after the work, consumer tolerates duplicates | | search 2, read the code | store the event ID, see `idempotency` |
| Key matches the required order | | search 3 | customer number as key |
| A broken message does not stop the partition | | search 4 | dead letter topic after N attempts. **Not if the order is fixed**, see below |
| Alert on backlog per topic | | search 4, monitoring | alert rule |

- Dynamic: `python3 tests/queue-saas.py selftest` shows duplicates, an undeliverable message and a backlog on a small test queue. Nothing was run against a real Kafka here.
