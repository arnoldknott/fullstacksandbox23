# Ancestor Socket.IO synchronization

## Contract

`parent-id` is the view's oldest ancestor. A connection receives readable
descendants of its namespace's resource type at every depth. One shared resource
keeps one identifier; each view tracks only its own hierarchy paths.

- REST remains the initial snapshot source. Parent-filtered snapshots now include
  readable descendants and readable hierarchy edges within that tree.
- The client subscribes to snapshot identifiers and supplies the snapshot cursor.
  Subscription acknowledgements authorize room membership; they do not carry a
  second entity snapshot.
- Existing `transferred`, `deleted` and `status` events remain in use.
  Relationship statuses retain the immediate `parent_id`; ancestor-room copies
  add `ancestor_id` for the receiving view and go only to those rooms, so the
  sender and admins receive the original status once. Cross-type child
  notifications use the child's namespace.
- Resource rooms route content updates. Ancestor rooms route small relationship
  or access-change notifications. The client reads an announced resource through
  the existing authorized read path.
- `linked` adds one edge. `unlinked` removes only that edge, then refreshes a
  child that still has a path in the view. A child with no remaining path is
  removed from that view, but a shared resource on another path is retained.
- Linking a resource that has descendants also sends one `linked` ancestor copy
  per edge inside the linked subtree to the new parent's room and its ancestors'
  rooms, in the namespace of each edge's child. Views of other resource types
  under the same `parent-id` therefore receive the whole subtree; the frontend
  opens one connection per relevant namespace with the same `parent-id`.
- After an unlink or delete, the server sends the existing `deleted` event to
  `parent:<ancestor>` for every resource that no longer descends from that
  ancestor, in the resource's own namespace. This covers descendants of other
  resource types and descendants behind them. A resource that keeps another path
  to that ancestor is not sent.
- `deleted` for the deleted resource itself remains namespace-wide: a deleted
  resource is removed from every view. No new event family, recursive frontend
  model, or per-parent connection manager is introduced.
- A connection without `parent-id` covers the whole namespace and joins the
  `unscoped` room. Creates and granted or changed access policies announce
  `shared` only to the members of that room whose user may read the resource,
  plus the resource's `resource:` room for policy changes. Removed access
  policies announce `unshared` to the whole `unscoped` room and the `resource:`
  room; each receiver's authorized read decides visibility. Parent-scoped
  connections are not in the `unscoped` room: tree
  newcomers arrive through `linked`, and tree access changes through ancestor
  copies.

## Access changes

After a share or unshare, the server sends the existing status to affected
ancestor rooms. Each client revalidates its held identifiers in batches of at
most 500. The server checks read access in one batched CRUD query per batch and
leaves rejected resource rooms before acknowledging. The client removes rejected
entities and prunes descendants that no longer have a path in that view; an
alternate path keeps a shared resource. Identifiers omitted from a batch are
untouched, and an error or timeout is not treated as rejection.

This is cooperative cleanup, not immediate server-enforced revocation: a client
can delay or ignore revalidation. Parent-room admission remains checked at
connection time.

A resource removed from a view by an unlink or tree departure stays in that
socket's `resource:` room, because Socket.IO cannot reliably list room members
across server processes. A later content update sent as `transferred` to that
room adds the resource to the view again. The ueber-group page currently prevents
server-side tree enforcement: its parent-scoped `/group` connection holds an
unscoped snapshot of all groups.

## Authorization and limits

Structural ancestor traversal determines where relationship identifiers,
inheritance and order are routed; it does not grant content access. As agreed,
there is no per-recipient precheck before sending those small notifications,
including links without `inherit`.
Each recipient's subsequent resource read uses existing CRUD authorization. A
denied read emits the existing `deleted` response to that socket and leaves its
resource and parent rooms. Anonymous reads still require public access policies.

Hierarchy-edge snapshots include only edges whose parent and child are readable.
Shared resources can therefore appear through multiple paths without bringing
unrelated resources from another tree into the view. Existing hierarchy CRUD
cycle prevention remains unchanged.
