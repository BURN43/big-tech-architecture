# Introducing Kubernetes responsibly (Stripe's lessons, basic CronJob pattern)
- Sources (read on 2026-12-26):
  1. Julia Evans / Stripe, "Learning to operate Kubernetes reliably", https://stripe.com/blog/operating-kubernetes, 2017-12-20
  2. Kubernetes Docs, "CronJob", https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/ (page without a date, current docs)
- Problem: A team wants to use container orchestration because others do, without operational knowledge and without a clear goal. Outages of the orchestrator affect everything.
- Core idea (own words):
  - Stripe did not start by moving everything to Kubernetes but with a limited need: reliably scheduling around 500 cron jobs on about 20 machines, with a team of 2 people (later 3 full-time; 5 months in total until all jobs were migrated). Goal as an SLO: 99.99% of jobs start within 20 minutes and run to completion.
  - Trust was built by: talking to other companies, reading the source code of the critical controller (cron controller: about 400 lines of Go), a load test (1,000 jobs/minute on 3 nodes did not work, 200 per minute did, the need was ~50), highly available etcd (3 replicas, the loss of a node practiced for real), a step-by-step migration with a way back in under 5 minutes (the same job definition generates Chronos AND Kubernetes config), game days with deliberately terminated API servers/etcd nodes, and investigating every finding (e.g. names over 52 characters are silently not scheduled, a scheduler crash every 3 hours).
  - Warning: The node controller can evict all pods on network problems; test settings such as `--pod-eviction-timeout` with a network partition. The flag comes from a 2017 text and could not be found in today's Kubernetes docs: look it up there before using it.
  - Kubernetes docs (control check): A CronJob creates jobs only "approximately once" per scheduled time. Two runs or none can happen, so jobs should be idempotent; name at most 52 characters; `startingDeadlineSeconds`, `concurrencyPolicy` (e.g. `Forbid`) and `timeZone` control missed runs, overlap and time zone; `TZ=`/`CRON_TZ=` in the schedule are not supported.
- Decision rule: If there is a clear business reason (not because everyone does it), deliberately keep the scope small, build a way back, practice outages in advance, then Kubernetes. Use a managed offering if possible (Stripe 2017: AWS did not have one yet; advice from other companies: prefer managed).
- When not to use: Few services, a small team without operational capacity, no need for scheduling/rolling updates: a simple platform is enough. Stripe: avoid alpha features.
- Unverified / gap: Stripe's numbers are from 2017 (Kubernetes about 1.8, very old); today's versions and managed offerings change a lot. No field report on service mesh read.
- Check in your own code:
  1. Is there a stated reason and an SLO for each scheduled service/job? (Search docs/README: `rg -n -i '\b(slo|sla)s?\b' .`)
  2. Cron/scheduler jobs idempotent, with a lock against double runs? (`rg -n -i --hidden 'cron|schedule' -g '!.git' .`; `concurrencyPolicy`/`startingDeadlineSeconds` in `*.yaml`)
  3. Job names/schedules with an explicit time zone (`timeZone`)? No `TZ=` in the schedule?
  4. How long does a rollback of a service take? Has it ever been tested?
  5. Has an outage been practiced deliberately (DB failover, one node gone)? Is there a monitor for a pod/job that does not start within N minutes?
  6. Resource/health checks set (`readinessProbe`, `resources.limits`)? (Own addition, not evidenced by the sources.)
