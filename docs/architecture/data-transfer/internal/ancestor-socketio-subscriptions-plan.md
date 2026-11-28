# Ancestor Socket.IO subscriptions

## Goal

Proposed: `parent-id=A` names the view's **oldest ancestor**. Synchronize readable
descendants of the namespace's type at every depth. Today, parent-filtered replay
and frontend relationship handling cover direct children only.

Reuse existing events, room types, data models and create/read/update/delete
(CRUD) authorization. No separate subscription manager or connection per parent.
Connections close with their view; slides are only an example. Do not change the
inner access-control layer. Keep parent-room admission at connection time.

## Behavior by mutation

Example: ancestor `A`, child `C`, grandchild `X`. The `X`-type connection was
opened with `parent-id=A` and is in `parent:A`.

An authorized `subscribe` or `read` of `X` joins `resource:X` regardless of depth;
replay also joins rooms for its results but currently filters to direct children.
Content updates then reach that room. Ancestor notifications discover structural
changes; they must not make unrelated resources visible.

`X` is one resource even when both `A → C → X` and `B → X` exist. Updates from
either view reach `resource:X`; linking a different `Y` only to `B` must not
introduce it into A's view.

| Mutation of `X` | Current delivery | Works at every depth? | Change |
| --- | --- | --- | --- |
| Content update (`submit:update`) | `transferred` to `resource:X`, joined as described above | Yes, once `X` is known | None |
| Delete | `deleted` to the whole namespace | Yes | None |
| Share / unshare | identity/resource rooms, or namespace-wide for public policies; client re-reads that identifier | Only that entity, not its descendants | Revocation below |
| Create under `C`, link `C → X` | `linked` to `resource:X`, `resource:C`, and `parent:C` when inheriting | No: `parent:A` is not reached | Backend 1 |
| Change link / unlink `C → X` | `resource:X` and `resource:C` | No | Backend 1 |
| Missed while disconnected | Replay of direct children of `A` only | No | Backend 2 |
| Read `X` with relationship data | Readable outgoing edges, plus incoming edge restricted to `A → X` | No: edge `C → X` is missing | Backend 3 |

Mutation payloads need no generation-specific fields: existing handlers accept
entity and immediate-parent identifiers. Discovery, replay and view membership
must remain tree-specific; readable does not necessarily mean inside this tree.

## Changes

Backend coordination belongs in [base.py](../../../../backend/src/routers/socketio/v1/base.py);
reuse existing CRUD queries rather than duplicate permission rules.

1. **Route small relationship notifications.** For create-with-parent,
   `link`, `changelink` and `unlink`, find affected ancestors through structural
   edges, regardless of `inherit`. Send existing statuses to ancestor rooms in
   the child's namespace with proposed `ancestor_id: A` context. Keep payloads
   limited to identifiers, status, inheritance and order; no labels or content.
   Do not add sender-side per-recipient access checks. Recipients use existing
   authorized reads for data. Capture affected ancestors before unlinking so
   former viewers can remove the relationship.
2. **Replay descendants.** Replace the direct-child restriction with authorized
   descendant membership. Keep existing cursor `subscribe` and entity events.
   Widening the filter alone does not prove relationship replay race-free.
3. **Read relevant relationships.** Include readable incoming edges such as
   `C → X`, without treating other readable parents of `X` as part of this view.
4. **Frontend** ([socketio.svelte.ts](../../../../frontend_svelte/src/lib/socketio.svelte.ts)
   `handleStatus`): extend direct-parent filtering; an ancestor connection accepts
   relationship statuses explicitly marked for its root, not every received status.
   Append on `linked` without replacing other edges, and fetch unknown children
   through authorized reads; refresh on `link-updated`; remove only the matching
   edge on `unlinked`. Reconcile tree membership as well as access: retain shared `X`
   while another path from `A` remains; otherwise remove it from this view and
   its subscriptions even if it remains readable elsewhere. Broad share/admin
   notifications must not introduce unrelated entities into an ancestor view.

The `/number` connection receives Number `X` and its immediate Text parent `C`
through relationship metadata; `ancestor_id: A` supplies view context, not the
placement parent. Parent-side copies may refresh `C` through `/text`.

## Reused work

- Keep failed-read room cleanup, child-type namespace routing and per-edge unlink.
- Keep REST snapshots followed by cursor `subscribe`, not snapshots in the
  acknowledgement. Verify relationship changes, empty snapshots and concurrent
  delivery; choosing the smallest cursor alone does not establish completeness.

## Compatibility and authorization

- No opt-in flag is needed: descendants appearing in setup's "add existing"
  candidates are intentional. Linking one higher up adds a relationship;
  moving it also requires unlinking the old parent. Existing hierarchy CRUD
  cycle prevention remains unchanged.
- Identifier/inheritance/order notification disclosure to tree-room members is
  accepted even when a subsequent child read is denied. This does not grant
  content access or permission to disclose labels, policies or resource fields.
  Anonymous reads still require direct public policies.
- Agreed delivery: small room status followed by a targeted authorized read.
  Denied viewers receive the existing failed-read response and room cleanup.
  No sender-side recipient prechecks and no whole-tree-reread event.

## Revocation

Approved work, not yet implemented:

1. Route access-change statuses to affected ancestor connections across resource
   namespaces. Reuse `status` with ancestor context; no new full-reread event.
2. Each connection re-sends its currently held identifiers to `subscribe`, in
   sequential batches of at most 500, without a replay cursor.
3. Reuse its batched access query; leave rejected resource rooms before replying.
   Identifiers absent from a batch are untouched.
4. Remove rejected local entities, selections and affected relationship references.
   Keep accepted entities and surviving tree paths. Errors/timeouts are not
   rejection. The acknowledgement does not refresh content or relationship data.

For `A → C → {X,Y}` and `A → D → X`, let `A → C` be non-inheriting with a
separate read grant on C; other edges inherit. Removing C's grant rejects C and
Y, but keeps D and shared X. No database entities are deleted.

This is cooperative-client cleanup, not immediate server-enforced revocation:
clients can delay or ignore it. Stale membership remains possible.

## Tests

Use the test environment: three-generation mutations and replay; unrelated-tree
exclusion; cross-type delivery; both readable and denied non-inheriting children;
anonymous content denial despite receiving a status; shared-resource unlink;
setup selections with descendants; snapshot/replay handoff; batched revocation
with alternate access paths and unchanged unrelated rooms. Content reads remain
access-controlled even when identifier-only notifications reach denied readers.
