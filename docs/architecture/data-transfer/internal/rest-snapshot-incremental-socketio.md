# REST snapshots and incremental Socket.IO

## Current contract

Initial collection state is loaded through REST snapshot endpoints. The frontend seeds its entity containers from those responses, then Socket.IO subscribes to the returned entity identifiers and handles cursor replay and subsequent mutations. Snapshot-aware connections set `data-on-connect=false`, which suppresses namespace collection transfer during connection. The parameter defaults to `true` when omitted and controls only the initial transfer; explicit reads, subscriptions, and cursor replay remain available.

Submit-only connections also set `data-on-connect=false`, omit `parent-id`, and do not emit `subscribe`. They disable incoming entity handlers but retain submission status events. The submission itself specifies its parent identifier, and normal authentication and authorization checks still apply.

Socket.IO submissions retain an entity identifier for updates or a temporary `new_*` identifier for correlating a creation status to a frontend draft. The backend excludes that temporary identifier before validating the create model and returns it as `submitted_id`. The frontend excludes read-only access and timestamp metadata from create and update payloads.

Each Text, Link, or Number submission saves one entity. The frontend strips
loaded relationship fields, including `link_children` on Text and `text_parents` on
Link, without changing the loaded entity. To create a child under an existing
parent, submit the child separately with `parent_id` beside its payload. To
attach an existing child, use the `link` event.

Pending access policies and hierarchies chosen before creation are stored in the entity container under the `new_*` identifier and submitted with the draft as `access_policies` and `hierarchies`. In a pending hierarchy, the draft's `new_*` identifier marks its end: the draft is either the child of an existing parent or the parent of an existing child. The backend rejects submitted hierarchies that do not connect the draft. The backend creates the entity, its access policies and each hierarchy in one database transaction under the hierarchy lock: the `new_*` identifier is replaced with the server identifier, and each hierarchy goes through the hierarchy CRUD with the same authorization checks as the `link` event, links to children first in their submitted `order`, then links to parents. The submitted `parent_id`, `inherit` and `label` become one more hierarchy; a repeated hierarchy is created once. If any step fails, nothing is stored and the client receives only an error status carrying the draft's `submitted_id`, so submitting again creates no duplicate. No failure access log is written, because the entity's identifier never got stored; the failure is recorded only in the application log, with the model and user identifier. [BaseCRUD.create()](../../../../backend/src/crud/base.py) takes the access policies and hierarchies along with the entity: it validates them before creating anything, then writes them in that transaction. In its `hierarchies`, the entity's end is `None` or the `new_*` identifier given as `submitted_id`; routers turn a `parent-id`, `inherit` and `label` input into such a hierarchy with `BaseCRUD.parent_hierarchies()`. The hierarchy lock is taken only when there are hierarchies. Files use the same steps in `FileCRUD.create_upload`: the bytes are streamed first, then the File row, its policies, its links and the bytes are committed together. After the commit, the backend emits `created`, followed by a `linked` status for every new link, as `link` does.

On `created`, [EntityContainer.replacePendingId()](../../../../frontend_svelte/src/lib/entityContainer.svelte.ts) moves the draft, its selections, its pending access policies, and its pending hierarchies to the server identifier. The following `transferred` event on a `request-access-data=true` connection replaces those policies with the complete server list, including the creator's `own` policy; the `linked` statuses update the moved hierarchies in place.

A draft moves from `pendingEntities` to `submittedEntities` when its create is sent, and from there to `entities` with its server identifier on `created`. The frontend never sends a second create for a submitted draft. A submit in that time waits for `created` and is then sent as an update with the content at that moment. A delete in that time removes the draft at once and sends `delete` for the server identifier once it arrives. An error status with the draft's `submitted_id` returns the draft to `pendingEntities`, so the next submit creates it again. User interfaces that keep a draft on screen while it is saved read it from both `pendingEntities` and `submittedEntities`.

Files are uploaded over REST. [AddEntityCard](../../../../frontend_svelte/src/components/AddEntityCard.svelte) sends the pending shares and links of a new File with its upload as the `access-policies` and `hierarchies` query parameters, in the same format as `submit`: the file's own `new_*` identifier, sent as `submitted-id`, marks the new File. The REST upload emits the same `linked` statuses after the commit.

## REST snapshots

Snapshot endpoints return an array of extended entity representations and expose the snapshot mutation position in the `X-Entity-Cursor` response header. [BaseCRUD.read_entity_snapshot()](../../../../backend/src/crud/base.py) applies authorization and supports optional parent filtering, metadata enrichment, effective access-right enrichment, and ordering.

Supported first-party collection values are:

- Repeated `include` parameters: `creation-date`, `last-modified-date`, `access-right`, and `hierarchies`.
- `sort=creation-date` or `sort=last-modified-date`.
- `direction=asc` or `direction=desc`.
- `parent-id=<UUID>` on hierarchical snapshot routes.

`include=hierarchies` gives each entity every relationship to its parents and its children whose parent and child the caller can read. It replaces the edges inside the scoped tree that a `parent-id` snapshot carries otherwise. Unscoped Socket.IO connections deliver the same set: extended reads with `request-access-data=true` and cursor replay. Parent-scoped connections keep the edges to children plus the edges to parents inside the scope.

Modification-date sorting uses the latest successful write, falling back to the creation date for an entity without updates. Both date sorts place missing dates last and break ties by entity identifier in ascending order. Sorting does not require the corresponding `include` parameter.

Snapshot endpoints currently exist for Presentation, Text, Link, Number, Question, Message, Numerical, DemoResource, ProtectedResource, ProtectedChild, ProtectedGrandChild, and Group.

The SvelteKit server uses [backendAPI.getSnapshot<T>()](../../../../frontend_svelte/src/lib/server/apis/backendApi.ts) to return `{ entities, cursor }` to pages. [SocketIO](../../../../frontend_svelte/src/lib/socketio.svelte.ts) seeds `EntityContainer` state from that object, including available access rights, policies, and hierarchies.

## Entity read cursors

Replay-capable entity collection and by-identifier reads expose `X-Entity-Cursor` without changing their response bodies. This covers Presentation, Text, Link, Number, Question, Message, Numerical, DemoResource, ProtectedResource, ProtectedChild, ProtectedGrandChild, User, and Group, including presentation path and user Azure-identifier lookups.

The view layer captures the cursor before reading entities. Each response requires one access-log maximum query; snapshot views reuse the cursor already captured by `read_entity_snapshot()` and do not query it again. Socket.IO and other direct create/read/update/delete (CRUD) callers do not incur this header query. Failed reads do not advertise a cursor.

Relationship creation, metadata changes, reordering, and removal are logged
as writes for affected Presentation, Text, Link, and Number identifiers.
Replay uses those entries to read the current authorized state for the
namespace; it does not resend the original relationship events.

### Reordering resource children

Call `SocketIO.move(childId, position, parentId?, otherChildId?)` to reorder a
resource child within one parent. The client defaults `parentId` to its
connection's parent and sends `move` with `child_id`, `parent_id`, `position`,
and, when supplied, `other_child_id`. `before` and `after` require a sibling
identifier; `start` and `end` use the full sibling order. This does not move a
child between parents and is not supported for identity hierarchies.

The event uses the `submit:update` guard and the same reorder operation as
`POST /api/v1/access/hierarchy/{parent_id}/move/{child_id}/{position}`. That
operation requires connect access to the parent and write access to the child
and any supplied anchor. An already satisfied move succeeds without changing
order. Every reorder status is `success: "moved"` with only one resource `id`.
The sender always receives it for the moved child. If order changes, each
affected resource room (the parent and children whose order changed) receives
it for its own resource. The client re-reads that resource to refresh
authorized relationship data instead of applying a local reorder or receiving
parent or sibling identifiers.

Excluded reads are authentication/session data (including `/user/me`), access-policy/right/log/hierarchy helpers, health checks, files, categories, tags, and the legacy public-resource implementation, whose mutations do not populate the replay log. Category/tag-filtered demo-resource reads are also excluded because replay does not reproduce those collection filters. Text, Link, and Number collection reads can expose a cursor when filtered by `label`, but replay does not reproduce that filter. Adding a header to an unsupported scope would not make its handoff replayable.

The server-side `backendAPI.getEntity<T>()` helper returns `{ entity, cursor }`; it and `getSnapshot<T>()` reject missing or malformed cursors. Cursors are replay positions, not response versions or cache validators.

## Detail-page loading

Presentation path and identifier reads, and Text, Link, and Number identifier reads,
accept `hierarchies=true`. This adds a top-level `hierarchies` array containing
only immediate outgoing edges whose parent and child pass the existing read
authorization checks. Public resources support this option for anonymous
readers. Each edge includes `parent_id`, `child_id`, `label`, `inherit`, and
`order`; clients can match `child_id` to loaded children and use the relationship
label for hard-coded presentation bindings. An empty result is `hierarchies: []`.
The option does not recursively expand content or include the child's links
to other parents. Omitted or false leaves the response body unchanged and skips
hierarchy enrichment. `X-Entity-Cursor` retains its existing behavior.

Link can have Text parents but no children. Its identifier read therefore
returns `hierarchies: []` when requested, even if a parent-scoped Link snapshot
includes the incoming relationship.

The shared Read model has an optional `hierarchies` field, omitted when unset.
[BaseCRUD.read_with_hierarchies()](../../../../backend/src/crud/base.py) reuses
the authorized hierarchy read. Future resource routes can opt into the same
schema and view helper without duplicating enrichment logic. Collection and
snapshot contracts are unchanged; the access-management hierarchy endpoint
still requires its existing authentication and authorization.

The presentation detail setup page reads `GET /presentation/{resource_id}`, `GET /access/policy/resource/{resource_id}`, and `GET /access/right/resource/{resource_id}` instead of loading the presentation collection. The by-id response keeps its existing presentation body and includes `X-Entity-Cursor`, captured before the authorized entity read. Access data is fetched after that response, ensuring its reads occur after the replay cursor. The frontend seeds a one-entity subscription with this cursor; question snapshots keep their own cursor. Reconnection uses the same subscription and replay path.

Question policies in presentation setup and answer policies in question setup are fetched through `POST /access/policy/resources`, restricted to the identifiers in their parent-filtered snapshots. Empty collections need no policy request. Presentation setup uses the `hierarchies` of its parent-filtered Text and Number snapshots unchanged, so edges below the presentation's direct children remain available; it does not overwrite them with the presentation's direct edges. Ueber-group detail loads its selected identity by identifier, then reads its access right and creation date. Its group collection remains a snapshot because the page also offers other groups for linking.

On the question setup page, new message answers start with no direct sharing grants. By default they inherit access from their question, so an answer to a public question can still be public. Before sending, the author can turn off inheritance or select direct grants. For a saved message, the table shows the current user's access, and owners can change direct grants using **Share with**.

## Socket.IO subscriptions

After connection, the frontend emits `subscribe` events sequentially and waits for each acknowledgement. Each event contains `entity_ids` and may contain `cursor`; batches contain at most 500 identifiers, and the frontend sends the cursor with the final batch. The acknowledgement contains `subscribed` and `rejected` identifier lists, or an `error`.

The backend validates identifiers, filters the requested entity query through the same read authorization used by CRUD operations, and enters only authorized `resource:<UUID>` rooms. When a cursor is supplied, mutation logs newer than that cursor are read for the namespace entity type. Replay on a connection with `parent-id` is limited to that parent's access-controlled children, matching the REST snapshot collection; other parents' entities are neither transferred nor added to resource rooms by replay. Active authorized entities are emitted through `transferred`. For a logged mutation, a snapshot entity that is deleted or no longer resolves in that authorized parent context is emitted through `deleted` to that socket; this does not necessarily mean it was deleted globally. Normal create, update, delete, share, link, and unlink events continue over Socket.IO after subscription. Update broadcasts for namespaces with extended read models include the saved creation and last-modified dates, so clients can reorder timestamp-based selections immediately. These shared broadcasts contain entity dates; effective rights and access policies remain specific to individual reads.

Authentication expiry, protected-room removal, reauthentication, and reconnect are specified in the [authentication session lifecycle plan](../../security/authentication-session-lifecycle-plan.md). After successful reauthentication, reconnection reuses this document's authorized subscription and cursor-replay path; it does not introduce full collection transfer or a separate recovery stream.

## Security invariants

Client-provided entity identifiers are subscription requests and never grant room membership. Snapshot reads, room subscriptions, replay reads, parent-room entry, and explicit single-entity reads remain access-controlled.

Anonymous REST creation requires `public=true`. A parent is optional; if one is
supplied, it must grant anonymous `connect` access. For Text, Number, and Link,
omitting `public-action` grants public read access. Socket.IO submissions also
default an omitted action on a public access policy to `read`. Anonymous reads
and updates require the corresponding read or write policy.

Room membership is checked at admission. Connections without `parent-id` join the `unscoped` room. Creates announce `shared` only to members of that room whose user may read the entity; access grants announce `shared` to those readers and the entity's `resource:` room. Revocations announce `unshared` to the whole room and the `resource:` room, and each receiver's authorized read decides visibility. Admins receive all statuses through the `role:Admin` room. On a `shared` or `unshared` status without `ancestor_id`, a client re-reads the entity; a parent-scoped client revalidates its held subscriptions when the status names its parent as `ancestor_id`. A failed entity read handled by the resource-error path removes that connection from the entity's `resource:` and `parent:` rooms and emits `deleted`. On `unlinked`, a parent-scoped client removes only that relationship, then re-reads the entity if another path keeps it in view and removes it otherwise. An unscoped client applies `linked`, `link-updated` and `unlinked` to each end of the relationship it holds: it updates or removes that edge in the end's hierarchies and never removes the entity. `linked` and `link-updated` statuses carry the edge's `label`, `inherit` and, for resources, `order`, so clients update held relationships without a re-read. Labels are public by design and must not contain secrets, so the statuses can carry them to every room member. A parent-scoped client re-reads only when a `linked` relationship it did not hold before may bring the entity into its scope. The server does not automatically re-check other room members or inheriting descendants when access shrinks, so stale memberships can continue receiving events. Expired authenticated sockets are disconnected; anonymous connections have no authentication-expiry bound. Public namespace behavior and authenticated guard behavior continue to use their configured policy and guard paths.

First-party query parameter names and serialized values use kebab-case. Python and TypeScript identifiers remain idiomatic, and externally defined protocol parameters retain their external spelling.

## Load-test protocol

The stage load test in [socketio-load.mjs](../../../../frontend_svelte/tests/stage-stress/socketio-load.mjs) models the production sequence: fetch REST snapshots, read entity identifiers and `X-Entity-Cursor`, connect with `data-on-connect=false`, subscribe in batches, wait for acknowledgements, hold connections, and report latency percentiles. It accepts `--users`, `--ramp`, `--hold`, `--timeout`, `--frontend-only`, and `--backend-only`.

It targets the public `34654/e26/introduction` presentation and therefore exercises anonymous snapshot and Socket.IO subscription behavior. It does not authenticate a user or test Socket.IO admission-ticket issuance.

### Configuration and execution

Copy `frontend_svelte/tests/stage-stress/.env.example` to the ignored `.env` file beside it and set the public frontend and backend origins. These values are URLs, not credentials:

```sh
cp frontend_svelte/tests/stage-stress/.env.example frontend_svelte/tests/stage-stress/.env
```

The recommended runner uses an ephemeral frontend test container, does not start the local test stack, and forwards all load-test arguments:

```sh
# Small smoke test
./scripts/socketio_load.sh --users=5 --ramp=5 --hold=10 --timeout=60

# Reference 200-user scenario
./scripts/socketio_load.sh --users=200 --ramp=30 --hold=30 --timeout=120

# Reference 500-user stress scenario
./scripts/socketio_load.sh --users=500 --ramp=30 --hold=30 --timeout=120
```

Use `--frontend-only` to load only the rendered frontend route. The default, or the explicit `--backend-only` flag, loads backend snapshots and opens three Socket.IO connections per simulated user.

It can also run directly inside a devcontainer that has Bun and the frontend dependencies installed:

```sh
cd frontend_svelte
set -a
. tests/stage-stress/.env
set +a
bun run test:stage:load -- --users=5 --ramp=5 --hold=10 --timeout=60
```

### Azure Container Apps live logs

After Azure login, set the workspace and the two non-secret project names used by OpenTofu:

```sh
WORKSPACE=stage
PROJECT_NAME=<project-name>
PROJECT_SHORT_NAME=<project-short-name>
RESOURCE_GROUP="${PROJECT_NAME}-${WORKSPACE}"
```

Stream each application in a separate terminal while the test runs:

```sh
az containerapp logs show \
  --name "${PROJECT_SHORT_NAME}-frontend-${WORKSPACE}" \
  --resource-group "$RESOURCE_GROUP" \
  --type console \
  --follow \
  --tail 100 \
  --format text
```

```sh
az containerapp logs show \
  --name "${PROJECT_SHORT_NAME}-backend-${WORKSPACE}" \
  --resource-group "$RESOURCE_GROUP" \
  --type console \
  --follow \
  --tail 100 \
  --format text
```

Measured stage results on 2026-09-09:

- 200 users over a 30-second ramp: 200/200 snapshot groups succeeded, 600/600 sockets connected, 600/600 subscriptions were acknowledged, and no errors occurred. Snapshot latency was p50 297 ms, p95 976 ms, p99 1162 ms; connection latency was p50 197 ms and p95 1039 ms; subscription latency was p50 100 ms and p95 523 ms.
- 500 users over a 30-second ramp: 500/500 snapshot groups succeeded, 1500/1500 sockets connected, 1500/1500 subscriptions were acknowledged, and no errors occurred. Latency increased as arrivals exceeded immediate processing capacity.
- 200 users after adding 100 Numerical rows: 200/200 snapshot groups succeeded, 600/600 sockets connected, 600/600 subscriptions were acknowledged, and no errors occurred. Snapshot latency was p50 1046 ms, p95 1515 ms, p99 1641 ms, max 1675 ms; connection latency was p50 214 ms and p95 329 ms; subscription latency was p50 167 ms and p95 292 ms.

Measured stage result on 2026-09-29 after the multi-provider session and Socket.IO admission-ticket work:

- `--users=200 --ramp=5 --hold=30 --timeout=90`: 200/200 snapshot groups succeeded, 600/600 sockets connected, 600/600 subscriptions were acknowledged, and no errors occurred. The run completed in 119251 ms. Snapshot latency was p50 12513 ms, p95 19354 ms, p99 20727 ms, max 21830 ms; connection latency was p50 2963 ms, p95 14573 ms, p99 68348 ms, max 68510 ms; subscription latency was p50 1005 ms, p95 5171 ms, p99 8868 ms, max 15529 ms. During the burst, a manually requested presentation page still loaded fresh in slightly over one second and subsequently in approximately 600–700 ms.
- `--users=500 --ramp=30 --hold=30 --timeout=90`: 498/500 snapshot groups succeeded, 1493/1500 sockets connected, 1492/1500 subscriptions were acknowledged, and five errors occurred. The run completed in 126198 ms. Snapshot latency was p50 14215 ms, p95 36661 ms, p99 43493 ms, max 47329 ms; connection latency was p50 8572 ms, p95 28284 ms, p99 36551 ms, max 45479 ms; subscription latency was p50 1245 ms, p95 16175 ms, p99 26956 ms, max 44243 ms. The backend reached approximately 99% CPU and one snapshot failed after its SQLAlchemy connection pool reached 40 pooled plus 35 overflow connections and timed out after 45 seconds. A second snapshot returned a presentation-not-found response, and two message-namespace connections timed out. This is a near-capacity stress result, not a verified 500-user service level.

The current verified target is therefore 200 concurrent simulated users and 600 Socket.IO connections under the tested burst. The 500-user run completed more than 99% of its snapshot, connection, and subscription operations, showing that practical capacity is close to 500 users, but it crossed the single-backend-replica reliability boundary. Increasing the database connection pool alone is not the preferred remedy because the backend CPU was already saturated and PostgreSQL load also rose substantially.

Before enabling multiple backend replicas, retain the Redis Socket.IO manager for cross-replica rooms and events and verify connection routing for the complete Engine.IO handshake and upgrade path. WebSocket connections remain attached to the replica that accepted them, but transports that use multiple HTTP requests require session affinity or WebSocket-only operation. Scale-out must also account for the database connection budget: each backend replica owns a separate SQLAlchemy pool, so multiplying replicas with the current pool limits can exceed PostgreSQL's connection capacity.

## Boundaries

The snapshot cursor covers entity mutation replay through the access log. Access-policy and hierarchy state can be included where a consumer requires it, but their handoff is not represented as a unified durable change stream. External and third-party data-transfer contracts are outside this internal contract and belong in a separate data-transfer documentation area.
