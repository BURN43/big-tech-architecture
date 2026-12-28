# Figma: real-time collaboration (property sync, last-writer-wins) and durability through a journal
- Topic: Several people edit the same document at the same time: how conflicts are resolved and how data loss on a server crash is limited. | Risk: medium (only relevant with real-time editing) | Keywords: figma, multiplayer, crdt, operational transform, last writer wins, websocket, checkpoint, journal, sequence number, write-ahead log, dynamodb, split brain
- Sources (1 and 2 read on 2026-12-26, 3 read on 2026-12-27; company blogs, own summary):
  1. Figma, "How Figma's multiplayer technology works" (Evan Wallace, 2019-10-16), https://www.figma.com/blog/how-figmas-multiplayer-technology-works/
  2. Figma, "Making multiplayer more reliable" (2022-10-20), https://www.figma.com/blog/making-multiplayer-more-reliable/
  3. Excalidraw, "Building Excalidraw's P2P Collaboration Feature" (2020-03-29), https://plus.excalidraw.com/blog/building-excalidraw-p2p-collaboration-feature (independent of Figma)
  Not read/gap: Linear Sync Engine (the page only returned a short teaser), Figma "Rust in production".

## Summary
- Setup (2019): Browser clients talk over WebSocket to one server process per document; the server is the central authority. On opening, a copy is loaded, after that changes flow in both directions. Offline editing: load a fresh copy on reconnect and apply the offline changes on top.
- Conflict rule: document = tree of objects, each object a map property→value. For each object and property, the server remembers the value that arrived last (last-writer-wins, without timestamps, because the server defines the order). Different properties or objects never collide. Consequence: editing the same text value at the same time yields A or B, never the mix; Figma accepts this because it is not a text editor.
- To avoid flickering, the client discards incoming server values that collide with its own not yet confirmed changes to the same property.
- Object IDs contain the client ID, so that offline creation stays unique. Hierarchy: the parent reference is a property on the child (identity is kept when moving); cycles must be resolved separately (A child of B and B child of A). Exact resolution: not read.
- Durability (2022): State lives in memory and was only written to S3 as a "checkpoint" every 30 to 60 seconds, so up to 60 s of loss on a crash and load peaks when all processes restart. New: a journal in DynamoDB with an increasing sequence number per file; after a crash, load the checkpoint and apply all newer journal entries. Goal: under 1 s of loss.
- Details: changes are written in batches (clients send every 33 ms); a lock entry (lock UUID per file) with conditional writes prevents two servers from writing to the same journal ("split brain"). The journal is not replicated across regions (according to the article, Global Tables would be about 6 times more expensive); instead everything is checkpointed within 30 minutes and S3 is replicated. Validation: rebuild checkpoint B from A plus journal and compare byte for byte; rolled out after around 400,000 successes. Today, according to the article, more than 2.2 billion changes/day, 95% persisted in about 600 ms (as of 2022).
- Counterexample Excalidraw (2020, source 3): The server only relays end-to-end encrypted messages and therefore cannot define an order. The rule sits in the data: union of all elements by ID, a `version` per element, the higher one wins; on a tie the smaller random number `versionNonce` wins, so that all clients end up with the same result. Deleted items stay as a marker (`isDeleted`), otherwise they would come back on merging. If two people change the same element, one change is lost; they accept that. Undo/redo was unsolved.
- Comparison: Figma decides per property through the server, Excalidraw per element through a version. Two people who change the color and position of the same object keep both in Figma, only one in Excalidraw (my inference).

## Decision / rationale
- The simplest rule that is enough for the product type: a central authority defines the order, last-writer-wins per property instead of a text algorithm. Figma deliberately rejected operational transforms as too complex for the purpose.
- Without an ordering authority (P2P, encrypted, offline first): a version per element, a fixed tie-break and deletion markers.
- For durability: small changes often into the journal, large snapshots rarely; a sequence number in both.
- When not to use: Real-time text editing (merging texts) needs OT or a text CRDT; Figma says so itself. A form-based product often only needs optimistic locking (`updatedAt`/version column) and last change wins with a warning. No journal needed if every change goes straight into a database transaction anyway.
- Unverified: behavior on cycles, scaling of the server processes, internal error rates.

## Verify
**(a) Static** (only for projects with real-time collaboration; otherwise do not apply this entry):

Run in the project folder (`rg` = ripgrep), each line on its own. No match means "unclear", not "ok".
```bash
# 1 Real-time layer: library, then calls
rg -n '"ws"|websocket|socket\.io|y-websocket|yjs|automerge|liveblocks|partykit' -g 'package.json' -g 'pyproject.toml' -g 'requirements*.txt' .
rg -n 'new WebSocket|WebSocketServer|\bio\(' -g '*.{ts,tsx,js,py}' .
# 2 Version or ETag check when saving
rg -n -i 'updatedAt|\bversion\b|If-Match|\betag\b|optimistic' -g '*.{ts,tsx,js,py,prisma}' .
# 3 Sequence number and snapshots
rg -n -i 'sequence|\bseq\b|lastEventId|checkpoint|snapshot' -g '*.{ts,tsx,js,py,prisma}' .
# 4 Behavior on reconnect
rg -n -i 'reconnect|onclose|offline' -g '*.{ts,tsx,js}' .
# 5 Deletion as a marker instead of removal
rg -n -i 'isDeleted|deletedAt|tombstone' -g '*.{ts,tsx,js,py,prisma}' .
```

| Check | ok / gap / unclear | Evidence | Smallest fix |
|---|---|---|---|
| Conflict rule documented (LWW per field, merge, lock) | | file/docs | define the rule |
| A simultaneous change to the same property cannot silently lose anything (version/ETag or server order) | | file:line | version column |
| Deleted items do not come back after merging (deletion marker or server order) | | schema | `deletedAt`/`isDeleted` |
| Changes get an increasing number/version | | schema | counter per document |
| Reconnect: the client fetches the current state and applies local changes | | file:line | resync path |
| At most one writer per document at a time (lock/routing) | | configuration | document→instance routing |
| Loss window on a crash known (snapshot interval) and accepted | | configuration | journal/WAL or a shorter interval |
| IDs created offline are collision-free (client ID/UUID) | | file:line | UUID instead of a counter |

**(b) Dynamic:** Static only. An honest dynamic test would need its own multi-client protocol with conflict cases for every project; a generic fixture would only test my imitation, not Figma's system. Simplest test of your own (not automated): two browser tabs, change the same property at the same time, compare the result after reloading; also kill the server process while writing and check how many seconds of work are missing.
- Not checked: Figma's source code, the tree cycle rule, scaling of the server processes. Numbers from 2022 are self-reported and certainly outdated by now (age 4 to 7 years; current values unknown).
- Self-assessment QUALITY.md: 1 source read 2; 2 core idea with numbers (30 to 60 s, <1 s, 400k, 2.2 billion, 600 ms) 2; 3 rule + when not to use 2; 4 checks 1 (static only, honestly labeled as such); 5 source diversity 2 (Figma and Excalidraw, independent, two different solutions, age stated) = 9/10, honestly 8.5.
