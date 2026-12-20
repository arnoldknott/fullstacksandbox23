# Recursive text and number resource plan

## Scope and decisions

This plan defines the Text, Number, and Link resource contracts and the subsequent
presentation evaluation and identity consolidation. Current interface behavior is
documented in the [data-model overview](README.md).

The initial work is limited to:

1. Shared resource and identity hierarchy cycle prevention.
2. Parallel `Text`, `Number`, and `Link` resources and interfaces. Text and
   Number can nest recursively; Link is a leaf. Presentations can have Text
   and Number children.

The next presentation will use the new resources to evaluate them. Existing
presentations and frontend endpoints will not be migrated as part of this work.
Question, Message, Numerical, the protected-resource family, and the existing
group interfaces remain available. Remove legacy interfaces and models only
after their existing data and all consuming presentations and frontend endpoints
have been migrated.

Multiple parents are supported. There is no stored generation number or
type-defined maximum depth. Concurrent hierarchy mutations use one
transaction-scoped advisory lock per hierarchy to protect cycle prevention and
relationship-label uniqueness. Audio, video, pictures, a generic media framework,
and an `internalText` interface are out of scope.

Application-group consolidation is planned below, but is not part of the initial
implementation. Its frontend is currently a developer playground rather than an
end-user dependency; its existing data and authorization behavior still need to
be preserved.

### Source organization

Group generic resources in `data.py` modules at each backend layer:

- `backend/src/models/data.py`
- `backend/src/crud/data.py`
- `backend/src/routers/api/v1/data.py`
- `backend/src/routers/socketio/v1/data.py`

These modules contain Text, Number, and Link, and later File, Code, and other
generic resources when their respective plans are implemented. Keep
application-specific resources such as Presentation in their own modules.
Sharing a source module does not merge resource models, endpoints, or namespaces.
File and Code remain outside the initial implementation scope.

## Resource model

Use the existing [model factory](../../../backend/src/models/base.py),
[BaseCRUD](../../../backend/src/crud/base.py), and
[ResourceHierarchy](../../../backend/src/models/access.py). Do not introduce a
parallel hierarchy table or a single-parent foreign key.

| Model | Attributes |
| --- | --- |
| `Text` | Required string `content`; nullable string `category`; nullable language code `language`; nullable encrypted string `confidential`; nullable fields default to null |
| `Number` | Required numeric `value`; nullable string `category`, defaulting to null; no language or tolerance field |
| `Link` | Required URL-validated string `url`; preserves the submitted string and has no category |

Labels belong to parent-child relationships, not to resource rows.

The numeric representation is a finite floating-point value, following Numerical.
Confirm a requirement for exact decimal arithmetic
before changing that representation; do not silently stringify values.

`confidential` preserves Message's existing behavior: plaintext in authorized
interface responses, encrypted at rest using the
[application encryption contract](../security/README.md#database-field-encryption).
It is not a separate field-level permission boundary. Public read access can
therefore expose its decrypted value.

Allow these resource edges:

```text
Presentation → Text | Number
Text         → Text | Number | Link
Number       → Text | Number
```

All three resources can be created standalone by authenticated callers. Link
can have multiple Text parents but no children. Child collections can be empty.
Presentation retains its Question relationship alongside Text and Number.

### Labels for coded interactive elements

Both hierarchies share an optional `label` field, defaulting to null. Standalone
entities have no label; each parent can assign its own label to a shared child.
Do not add a resource-row
label or duplicate the child's registered type on the edge. Only resource
relationships carry an `order`.

When present, a label must be non-empty and contain only lowercase ASCII letters,
digits, and hyphens: `^[a-z0-9-]+$`. Reject invalid values rather than silently
lowercasing or sanitizing them. An absent label is null.

A presentation can hard-code semantic labels such as `heading`, `closing`, or
`participant-count` to bind its interactive elements to database resources.
Labels may be publicly visible and must not contain secrets. They identify the
element's resource under its parent, not every live response submitted to it.
Response relationships can remain unlabeled and use resource and parent/child
identifiers.

Labels must be unique among a parent's labeled children of the same concrete
type. Resolve a coded resource binding by `(parent identifier, resource type, label)`,
then retain the resolved resource identifier for updates and subscriptions.

The rules are:

- Different parents can have different resources labeled `heading`.
- The same resource can be reused under multiple parents with different labels,
  the same label, or no label on each relationship.
- A parent cannot have two different Text children labeled `heading`, or two
  different Number children labeled `heading`. The same rule applies to Link.
- A Text parent can have a Text, Number, and Link child all labeled `heading`.
- Any number of unlabeled child relationships are allowed.
- Creating or linking a child with a relationship label must check its parent's
  labeled children of the same type.
- Changing a relationship's label checks that parent only and does not change
  labels under other parents.
- Removing a relationship removes its label binding, not the shared child.

Enforce uniqueness in the shared hierarchy mutation transaction under the
corresponding hierarchy's advisory lock, including concurrent links and
relationship-label changes. Join child identifiers to `IdentifierTypeLink` to
compare child types. Check all same-type siblings, including inaccessible
ones, after ordinary authorization; return a generic conflict without disclosing
the conflicting child.

Pydantic validates label syntax, not concurrent uniqueness. Do not introduce a
cross-type `UNIQUE(parent_id, label)` constraint or duplicate child types to
construct a unique constraint. All application writers must follow the shared
transaction and locking protocol.

A label is an addressable role, not a sorting key. A coded presentation can place
`heading` and `closing` in separate layout slots without consulting hierarchy
order. Hierarchy order still applies to consumers that render a generic sequence.

### Categories for frontend interpretation

Text and Number each have an optional `category`, defaulting to null. When set,
it must be non-empty and contain only lowercase ASCII letters, digits, and
hyphens: `^[a-z0-9-]+$`. Reject invalid values rather than silently normalizing
them. Categories are freely chosen strings, not a backend-defined taxonomy.

The frontend can use a category to choose a component or how to display and
interact with a resource. For example, `question`, `answer`, or `description`
might select different text components, while `vote-count` might select a numeric
display. These are illustrative frontend conventions, not backend-enforced
meanings. The next presentation can explore what is useful.

Unlike a label, a category does not identify a particular resource. It is not
unique: multiple resources, including siblings and resources of different types,
may share it. A category belongs to the resource and therefore stays the same
under all its parents. It does not grant access or change hierarchy semantics;
the frontend must not rely on it for authorization. Content and category remain
visible to callers allowed to read the resource.

### Ordering

Use the existing `ResourceHierarchy.order` to arrange a parent's children,
including Text, Number, and Link together under a Text parent. Order belongs to
the parent–child relationship, so a shared child can occupy different positions
under different parents.

For example:

| Hierarchy order | Child |
| --- | --- |
| 1 | Text: “Participants” |
| 2 | Number: `42` |
| 3 | Text: “Thank you” |

When displaying a mixed sequence, the consumer uses each accessible child's
parent-edge order to combine the child collections. A presentation
using labels for fixed layout slots, or displaying the collections separately,
does not need to combine them. No new unified collection endpoint or media
abstraction is needed.

### Interactive question and responses

Hierarchy also represents relationships between interactive content, rather than
just the order in which siblings appear. For example:

```text
Presentation
└── Text: “What would you like to explore?” (label: topics-question)
    ├── Text: “Community gardens” (a participant's answer)
    │   ├── Text: “How could we get started?” (another participant's comment)
    │   └── Number: 3 (a vote count)
    └── Text: “Shared workshops” (another participant's answer)
```

The presentation code can resolve `topics-question` under its presentation and
use the resulting identifier to subscribe and attach answers. Answers are created
on the fly and need no labels; their identifiers identify them for later
interactions. A comment or a numeric vote count can be linked to an answer, and
further discussion can extend the hierarchy as needed. The presentation determines
what these resources mean; the hierarchy does not by itself implement voting or
enforce one vote per participant.

Reads load one level at a time, so retrieving comments or vote counts requires
reading the relevant answers as parents. Each edge can propagate permissions when
`inherit=true`; every returned resource is independently checked for read access.
Anonymous participants still require the appropriate direct public policies and
endpoint admission described below.

## Step 1: shared cycle prevention

### Invariant

Both hierarchies must be directed acyclic graphs. Before inserting
`parent → child`, reject:

- a direct self-link; or
- a link where the proposed parent is already reachable from the child.

Inspect all structural edges, including `inherit=false`. Permission inheritance
being disabled does not make a structural cycle acceptable.

### Enforcement

Implement the reachability check at the shared
[hierarchy CRUD creation boundary](../../../backend/src/crud/access.py), after
ordinary endpoint/row authorization and allowed-type checks, and before insertion.
REST hierarchy operations, Socket.IO linking, and child creation must use that
same boundary.

The reachability query must examine the complete relevant hierarchy rather than
an access-filtered fragment. Otherwise an inaccessible intermediate node could
hide a cycle. Return a generic conflict without disclosing the hidden path.

Use a recursive Common Table Expression (CTE) that deduplicates visited
identifiers, so the check also terminates if pre-existing data contains a cycle.
Retain direct self-link validation; a database self-link check constraint can
reinforce it through the normal schema migration workflow. Indirect-cycle
prevention is not supplied by that constraint.

Preserve unrelated authorization errors and established access checks. Ensure
cycle conflicts are logged and propagated explicitly rather than swallowed or
turned into success-shaped results. Inspect existing hierarchy data before
deployment; report existing cycles for deliberate correction, not automatic
deletion.

### Concurrent hierarchy mutations

Use PostgreSQL transaction-scoped advisory locks, not physical table locks or
session-scoped advisory locks. Use one stable, application-wide lock key for
`ResourceHierarchy` mutations and a different key for `IdentityHierarchy`
mutations. The locks require no additional stored rows or copied entity data.
Resource and identity hierarchy mutations can proceed independently; mutations
within one hierarchy serialize.

Every application hierarchy writer must use the shared protocol, including REST,
Socket.IO, parent-attached creation, unlinking and deletion cleanup, relationship
label and ordering changes, provider membership synchronization, and account-merge
hierarchy remapping. Operations touching both hierarchies acquire both locks in a
fixed global order. Locking only the proposed parent and child is insufficient:
concurrent edges with disjoint endpoints can collectively close a cycle through
existing paths.

Keep the protected transaction short:

1. Perform outer endpoint/event admission before acquiring the lock.
2. Acquire the appropriate advisory transaction lock before graph-dependent
   authorization, validation, and mutation.
3. Preserve existing row authorization and allowed-type checks. Run reachability
   and applicable label checks against the graph visible after acquiring the
   lock, not a stale pre-lock snapshot.
4. Apply the mutation and its dependent database changes in the same transaction.
   Shared helpers must not commit partway through the operation; use flushing
   where necessary and let the operation's transaction owner commit or roll back.
5. Commit before publishing success or incremental mutation notifications.

Release is automatic on commit or rollback, and when PostgreSQL detects a lost
connection and aborts its transaction. Explicitly roll back failed or cancelled
operations before reusing a connection. Bound lock waits and statement execution,
and handle idle-in-transaction abandonment with appropriate database timeouts.
A statement timeout does not replace transaction rollback. Log and propagate
timeout failures explicitly; do not report an uncommitted operation as successful.

Ordinary reads and content-only updates do not acquire these advisory locks.
Do not hold the critical section across external network calls or frontend
interaction. Hierarchy-write contention can increase waiting time, but these
advisory locks do not themselves block ordinary reads.

The guarantee depends on every hierarchy writer participating. Direct database
maintenance must follow the same locking and validation protocol; advisory locks
do not constrain arbitrary SQL that ignores it. Existing cycles still require
the pre-deployment audit and deliberate correction described above.

### Permission traversal remains independent

Preserve [effective permission evaluation](../security/inner-access-control.md):

- identity inheritance walks upward through `inherit=true` edges;
- resource inheritance walks downward through `inherit=true` edges;
- permissions can propagate through arbitrarily many generations;
- authenticated callers retain existing direct, public, inherited, and
  administrator behavior;
- ordinary anonymous read/update checks retain direct public-policy behavior.

Do not limit permission traversal to the content returned by a read.

[BaseCRUD.read](../../../backend/src/crud/base.py) separately loads immediate
declared hierarchy relationships using `selectinload` and independent
`filters_allowed(Action.read)` checks. Models with self-links apply those
criteria per relationship loader. Ordinary reads do not fetch edge metadata.
Configured parent relationships are included as well as child relationships.
Recursive permission CTEs compute accessibility; they do not recursively fetch
content. See [collection child loading](../security/collection-child-loading.md).

## Step 2: parallel resource interfaces

### Backend integration

Register Text, Number, and Link through the shared resource types, model imports
and forward-reference rebuilding, allowed hierarchy types, CRUD registration,
REST router mounting, and Socket.IO namespace mounting. Reuse existing helpers and expose thin
resource-specific adapters rather than a new configurable endpoint framework.

REST interfaces under `/api/v1/text`, `/api/v1/number`, and `/api/v1/link` support:

- collection and identifier reads;
- parent-filtered snapshots with existing include/sort options;
- standalone or parent-attached creation;
- updates and deletion.

Accept labels as relationship input on parent-attached creation and hierarchy
link/update operations, not as resource content attributes. Require a parent
for a supplied relationship label, and preserve existing hierarchy-update
authorization when changing it.

Support frontend-to-backend label lookup through the resource collection
endpoints, for example:

```text
GET /api/v1/text?parent-id=<parent-id>&label=heading
GET /api/v1/number?parent-id=<parent-id>&label=participant-count
GET /api/v1/link?parent-id=<text-id>&label=source
```

The endpoint selects the resource type, and `parent-id` is required when filtering
by `label`. Preserve the collection response shape and apply the existing parent
and child read-access checks; an inaccessible match must not be disclosed.
Consumers can retain the resolved child identifier for subsequent operations.

Return labels in the existing extended Socket.IO read (`request-access-data=true`),
alongside the other access-filtered edge fields: `parent_id`, `child_id`, `inherit`,
and `order` for resource edges. The frontend can match edges to children by
identifier. Presentation path and identifier reads, and Text and Number
identifier reads, also return immediate outgoing edge records when
`hierarchies=true` is requested, including for authorized anonymous readers.
Omitted or false preserves the ordinary response. Parent-filtered snapshots
include their access-filtered scoped hierarchy records; incremental
notifications do not include labels. Link identifier reads also accept
`hierarchies=true` but return an empty array (no outgoing edges). Dedicated
hierarchy endpoints retain their existing authorization, and label lookup by
parent remains available without requesting extended data.

Use explicit framework aliases for first-party query parameters such as
`parent-id` and `public-action`. Enforce the allowed parent and child types through
the shared hierarchy rather than adding routes for each type combination.

Use `/text`, `/number`, and `/link` Socket.IO namespaces with the established read,
subscribe, submit, link, unlink, delete, share, and ordering mechanisms.
Submit each resource separately. Creating a Link child uses `/link` with
`parent_id` beside the payload; attaching an existing Link uses the `link`
event. Loaded child arrays on Text are read-only.

Follow [REST snapshots and incremental Socket.IO](../data-transfer/internal/rest-snapshot-incremental-socketio.md):
cursor headers, authorized subscriptions, parent-scoped replay, and mutation
notifications must continue to work. Snapshot-aware connections must not receive
an additional full collection transfer.

Future live synchronization across ancestors is described in the
[ancestor Socket.IO subscriptions plan](../data-transfer/internal/ancestor-socketio-subscriptions-plan.md).

### Bounded relationship representations

Keep content responses one hierarchy level deep. Self-related and mutually
related models must not serialize the whole graph or recurse back through parent
references. Keep direct related entities attribute-only through the shared read
path, reusing normal Read schemas without per-model depth flags or a legacy mode.
Retain identifier and attribute information and independent row-level filtering.

Verify this for collection reads as well as identifier reads: loading several
related top-level entities in one database session must not accidentally produce
deeper responses through shared in-memory instances.

### Admission and row permissions

Retain provider authentication and guards. Anonymous admission is an alternative
for approved operations, not a replacement for trusted caller identity.

| Operation | Admission and inner access requirements |
| --- | --- |
| Read, snapshot, subscribe | Anonymous admission allowed; enforce per-row `read` access |
| Standalone create | Authenticated creation is allowed. Anonymous REST creation requires `public=true` and defaults an omitted `public-action` to `read` for Text, Number, and Link. Socket.IO submissions require a public access policy and default its omitted action to `read`. |
| Parent-attached submission | A parent is optional. If supplied, it must grant public `connect` for anonymous callers. The created resource receives the specified public action or defaults to `read`. |
| Update | Anonymous admission allowed; require direct public `write` or `own` on the target for anonymous callers |
| Link an existing child | Preserve `connect` on the parent and `own` on the child; anonymous admission does not remove either check |
| Delete, share, manage policies | Keep authenticated admission and established ownership checks |

The action order remains `own > write > connect > read`. No new action vocabulary
or deny-policy semantics are introduced.

Anonymous creation has no pre-existing child row to authorize. Require an
explicit opt-in to public creation; if the public action is omitted, grant
`read`. For Text and Number, when a parent is supplied, check its public
permission for `connect` before creating the child; parentless creation does
not require that check. Do not broaden the parent check through authenticated
inheritance on the temporary identity. Link uses the shared parent `connect`
check when a parent is supplied.

Reuse existing public-policy creation and validate requested actions before
persistence. Public read on a parent does not permit submissions. Anonymous
update must not change hierarchy or policy data through content fields.

Do not split Text into internal/external models now. A future protected interface
over the same data would not itself make a row internal: other interfaces would
still expose it when their admission rules and its public policies permit access.
Any future requirement for mandatory outer authentication must be enforced across
all interfaces accessing the affected rows.

### Focused validation

Run tests inside the dedicated test environment using existing tooling. Cover:

- self-links and indirect cycles in both hierarchy tables, including
  non-inheriting edges and inaccessible intermediate nodes;
- allowed shared-child/diamond graphs, with no false cycle rejection;
- concurrent links that would collectively create a cycle, including disjoint
  endpoints, in both hierarchies; lock release after commit, rollback, and
  cancellation; lock-wait timeout handling without partial mutations or
  successful notifications; independent resource/identity locks and ordinary
  reads remaining available during contention;
- same-type and cross-type Text/Number edges and Presentation children;
- Link URL validation, separate submission under Text, and parent-scoped
  relationship replay;
- effective permissions beyond the single fetched content level;
- inaccessible immediate relationships being omitted without hiding an
  accessible parent;
- bounded representations for both identifier and collection reads;
- nullable language, numeric validation, and confidential encryption/decryption,
  including related texts loaded from a Number or Presentation;
- optional relationship labels and allowed characters, deterministic
  access-filtered label resolution by parent and resource type, rejection of
  same-type duplicate labeled siblings, acceptance of matching labels across
  types and parents, different labels for a shared child under different parents,
  parent-local label changes, concurrent uniqueness, and unlabeled response
  relationships;
- endpoint lookup by parent and label, requiring a parent for label filtering;
  correct parent-scoped labels in extended reads without disclosing inaccessible
  bindings, and no labels in ordinary entity reads or notifications;
- optional categories on both resource types, validation of allowed characters,
  repeated categories among siblings, and category updates through the existing
  access-controlled interfaces;
- public read versus connect versus write, anonymous submission/update failures,
  authenticated standalone creation, and ownership-protected operations;
- snapshots, cursors, subscriptions, parent-scoped replay, and incremental events;
- multiple-parent ordering and deletion without deleting shared standalone
  children;
- preservation of existing quiz, presentation, protected-resource, and identity
  behavior.

Use exposed REST endpoints and Socket.IO events for their behavior, plus focused
shared-helper tests where needed. Do not introduce migration-specific tests for
ordinary autogenerated tables/constraints.

Leave models ready for the developer to generate the development migration using
the [existing migration workflow](../../postgres/README.md#schema-migration-workflow);
do not hand-author or pre-generate ordinary schema revisions.

## Step 3: application-group consolidation

Consolidate application-managed UeberGroup, Group, SubGroup, and SubSubGroup into:

```text
Group → Group | User
```

Use `IdentityHierarchy` and the same shared cycle-prevention mechanism. Preserve
upward identity permission inheritance, multiple parents, group attributes,
access-policy semantics, and administrator exceptions. Resource and
identity hierarchies remain separate tables with different inheritance directions;
their shared structure does not mean merging them.

Keep provider-backed AzureGroup distinct. Its provider identity and integration
semantics are not merely another application-group nesting level.

### Group categories

Add an optional Group `category`. When present, it is a non-empty value
containing only lowercase ASCII letters, digits, and hyphens (`^[a-z0-9-]+$`).
Reject invalid values rather than silently normalizing them.

The frontend can use category values such as `ueber-group`, `sub-group`, or other
development-defined categories to choose icons and presentation behavior.
These categories replace separate generation-specific interface families; they
do not introduce new models, endpoints, or namespaces per category. Categories do not
determine hierarchy depth, membership, or authorization.

Group categories are reusable classifications. Multiple groups, including
siblings, can share a category.

Implementation order:

1. Extend Group to accept Group children and User members, add the category and its
   validation, and preserve existing inheritance semantics.
2. Update playground frontend consumers to the single Group REST interface and
   namespace, including category-based icon selection and
   snapshot/subscription/replay behavior.
3. Retire legacy group models, endpoints, and namespaces after their consumers
   and tests have been converted.

Existing application-group data is disposable; do not write data-migration
scripts for it. Apply the required schema changes through the existing
development migration workflow before using the updated model.

Existing test names can retain “über”, “sub”, and “sub-sub” as descriptions of
positions in the graph. Their fixtures use Group with `ueber-group`, `group`,
`sub-group`, and `sub-sub-group` categories; all interface calls use `/group`.
Identity-inheritance regression scenarios retain their original hierarchy
levels through recursive Group edges. Categories neither prohibit links across
levels nor make Group children dependent on a parent for existence.

Frontend identity pages use `/group` snapshots and the `/group` Socket.IO
namespace. The all-identities view selects category `ueber-group`, and the shared
`/identities/group/[groupId]` detail view creates children with the fixed category
`group` and accepts optional parent-specific labels. Group labels follow lowercase
kebab-case and must be unique among a parent's Groups. Linked children follow
`child_groups`; the full authorized Group snapshot keeps standalone and unlinked
groups available for linking. Category filtering is a live presentation
projection, not a snapshot or subscription boundary.

## Step 4: build the next presentation

The developer builds the next presentation using the parallel Text/Number
interfaces, labeled interactive elements, optional categories, and live
submissions. Leave existing presentations on their current interfaces.

## Step 5: evaluate the new presentation

Evaluate the new models' behavior and usability in that presentation, including
labels, category-driven components, nested responses, access policies, ordering,
and real-time updates.
Use the results to decide whether adjustments are needed before migrating old
presentations.

## Later resource migration

Migrate existing presentations only after evaluation. Do not dual-write all
legacy resources.

Later migrations must preserve identifiers where feasible, hierarchy edges,
per-parent order, inheritance flags, policies, and relevant access-log/replay
history. Resolve type registration and compatibility references deliberately.
Confidential ciphertext must be decrypted and re-encrypted for its new row
location; copying Message ciphertext directly to Text violates associated-data
binding. Retain Numerical tolerance in the legacy model until that model is
retired; do not add it to Number.
