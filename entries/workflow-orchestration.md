# Controlling long processes reliably (workflow engine: Conductor, Temporal)
- Sources (read 2026-12-26):
  1. Netflix Technology Blog, "Netflix Conductor: A microservices orchestrator", https://netflixtechblog.com/netflix-conductor-a-microservices-orchestrator-2e8d4771bf40, 2016-12-12
  2. Temporal Docs, "Temporal Workflow" (Encyclopedia), https://docs.temporal.io/workflows (date not shown, state when read: Copyright 2026)
  3. Microsoft, "Saga distributed transactions pattern" (section on orchestration vs. choreography), https://learn.microsoft.com/en-us/azure/architecture/patterns/saga
- Problem: Processes across many services take minutes to days (Netflix: check content, encode it, send it to the CDN). With pub/sub and direct REST calls, the process is scattered across the code of many applications. Nobody can say what is still open for a given film.
- Core idea (own words):
  - Conductor: The process is a versioned JSON blueprint (tasks, fork/join, decision, sub-workflow). A "decider" combines blueprint and current state and schedules the next task in a distributed queue. Workers are idempotent, stateless functions that fetch tasks by polling; polling allows backpressure and autoscaling by queue depth. Per task: retry count, timeout, delay (example in the source: `retryCount 3`, `timeoutSeconds 1200`, `retryDelaySeconds 600`). Netflix states just under 1 year of operation and over 2.6 million process runs (its own figure, as of 2016). Reasoning against choreography: the process is embedded in several apps, tight coupling, no answer to what is still missing.
  - Temporal: The process is normal code (Go, Java, TypeScript, Python). State is a complete event history; after a crash the code starts from the beginning and is replayed with the history. So workflow code must be deterministic (no clock time of its own, no randomness, no network calls). Everything that touches the outside world (API, DB, LLM) belongs in activities; their result is stored once and reused during replay.
  - Azure's view: Orchestration suits complex processes and avoids cycles, but brings a central coordinator as a point of failure; choreography is enough for few services.
- Decision rule: If a process has more than ~3 services or steps, takes hours/days, and needs waiting times, retries and visibility ("where is it stuck?"), then use a workflow engine instead of scattered queues and cron. Code-first (Temporal) if the team would rather maintain code than JSON, blueprint (Conductor) if non-developers should see the process.
- When not to use: Short, linear actions in one service; simple cron/queue tasks. An engine means running it yourself (database, queue, workers). Temporal replay: code changes to running processes need versioning (the docs mention "Patching" as a separate topic, not read here).
- Unverified / gap: The Conductor article is from 2016; current project status not checked. The Temporal page is vendor documentation, not an independent measurement. Step Functions NOT read.
- Check in your own code:
  1. Which processes run over several steps or days (onboarding, donation sequences, imports)? Where is their state? (`rg -n -i '(status|state).*(pending|processing|failed)|enum .*(status|state)|cron|setTimeout' .`)
  2. Is there a retry count, timeout and backoff per step, or only a global `try/catch`?
  3. Are steps idempotent (see idempotency.md) if workers get the same task again after a crash?
  4. For any instance, can you see which step it is at and why (admin view/logs with instance ID)?
  5. If using an engine: is workflow code free of `Date.now()`, `Math.random()` and direct HTTP calls? Is there a versioning rule for running instances?
