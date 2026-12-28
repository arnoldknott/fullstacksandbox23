# Connection dialog

[`ConnectDialog`](../../../frontend_svelte/src/components/ConnectDialog.svelte) visually connects one entity, the current entity, to its parents and children. The parent–child relationships, their `label`, `inherit` and `order`, are described in the [data-model architecture](../../architecture/data-models/README.md). Shared building blocks such as `ActionButton` and `CategoryBadge` are described in the [data user interface](./data-user-interface.md).

## Interface

```svelte
<ConnectDialog {socketio} {resourceId} related={{ text: textSocketio, number: true }} />
```

| Property | Meaning |
| --- | --- |
| `socketio` | The Socket.IO instance of the current entity's type. Its namespace decides the entity type. |
| `resourceId` | The id of the current entity within `socketio`. |
| `related` | Optional. Per related type, either an existing Socket.IO instance, which is used as is (for example pre-loaded from a REST snapshot), or `true`, which makes the dialog open and close its own connection. Unlisted types are not offered. |

Only types that can be a parent or a child of the current type are offered. `resourceRelations` mirrors `ResourceHierarchy.relations` in the backend and must stay aligned with it. Without explicit `true`, the dialog opens no connections of its own, to avoid loading data the page did not ask for.

`ActionButtons` shows it in the modal behind its Connect button, so every list of stored entities with `ActionButtons` (Presentations, Texts, Numbers, Files, Questions) offers it. The dialog is mounted only while the modal is open, so its own connections close with the modal. `ActionButtons` passes its optional `related` property through; without it, every type related to the entity's type is set to `true` (`ownConnectionsFor`).

The setup forms of Presentations, Texts, Numbers and Files ([`PresentationForm`](../../../frontend_svelte/src/routes/%28layout%29/presentation/%28protected%29/setup/PresentationForm.svelte), [`TextForm`](../../../frontend_svelte/src/routes/%28layout%29/text/%28protected%29/setup/TextForm.svelte), [`NumberForm`](../../../frontend_svelte/src/routes/%28layout%29/number/%28protected%29/setup/NumberForm.svelte), [`FileForm`](../../../frontend_svelte/src/routes/%28layout%29/file/%28protected%29/setup/FileForm.svelte)) show it in their Connections section, both when adding and when editing. `canConnect` decides whether the section appears: for new entities always, for stored ones with own, write or connect access. `ownConnectionsFor(type)` sets `true` for every type related to `type`; the forms and `ActionButtons` use it. The [components playground](../../../frontend_svelte/src/routes/%28layout%29/playground/components/+page.svelte) shows it with offline demo data from [`connectDialogFixtures.ts`](../../../frontend_svelte/src/routes/%28layout%29/playground/components/connectDialogFixtures.ts) in the development section.

## Layout

Three horizontal carousels are stacked vertically:

1. **Parents:** connected parents first, oldest first by their creation date, or by their last modification date without one; parents without dates follow in the order their links arrived. Then all other possible parents. Parent links have no order of their own.
2. **Middle:** the current entity. When a connected parent is in the middle of the parents row, this row shows all children of that parent (the siblings of the current entity) in their order, with the current entity among them.
3. **Children:** connected children first, in their order, then all other possible children.

On the left, each row has its own controls, centred next to it. The vertical button groups follow the look of the view selector in `EntitySection`; a dimmed button is not pressed. Each filter applies only to its own row:

- **Type selector (parents and children):** selects the shown types, with the same type icons as the sidebar. It appears only when more than one type is possible.
- **Connection selector (parents and children):** shows only connected entities (link icon), all entities (asterisk icon, the default) or only not-connected entities (unlink icon).
- **Text filter (all three rows):** the filter button opens a field that slides out over the row. Entities match when their name, content, URL or value, their category or their type contains the text, ignoring case. In the middle row, the current entity always stays; only its siblings are filtered. Escape, Enter, or a click outside closes the field; the filter stays active and the button stays pressed, like the selector buttons.

### Tiles

A tile shows the type icon and, if set, a read-only medium `CategoryBadge` in its header, and the entity's name, content, URL or value in its body. The body is cut after three lines with an ellipsis; lines wrap evenly, words are hyphenated, and long strings such as URLs break anywhere. The current entity uses the primary-container colours, all other tiles the base colours.

Parent tiles carry a medium connect `ActionButton` centred on their bottom edge, child tiles centred on their top edge, half inside and half outside the tile. It shows `connect` for possible and `disconnect` for connected entities. New connections start without access inheritance and are appended at the end of the connected tiles.

### Connection lines

Curved secondary-coloured lines join the current entity with each connected parent and child. They end on the outer tip of the connect button. A solid line inherits access, a dotted one does not. While a connected parent is in the middle, thinner secondary-container lines join it with the siblings.

In the middle of each line to a fully visible tile sits a small chip that shows the inheritance icon and the label, if set. Clicking it opens an options pill on the line:

- **Label:** a text input; leaving it saves, an empty value removes the label.
- **Inherit:** an `ActionButton` toggling between `inherit` (`fmicon:copy-outline`) and `inherited` (`fmicon:copy-success`). Its tooltip explains the effect: it shows on hover and keyboard focus, and on touch devices a tap pins it open until the user taps elsewhere.

Escape, moving the focus elsewhere or a click outside closes the pill.

## Carousel behaviour

- Each row scrolls freely and stops anywhere: dragging a tile, a horizontal wheel or touchpad gesture, the chevrons on both sides (one tile per press), or clicking a tile, which centres it.
- The tile closest to the middle is the selected one. On small screens one tile is fully visible, on wider screens more, always an odd number, at least 160 px per tile.
- Tiles beyond the visible ones stack up at both ends of the row, following FlyonUI's `stack-bottom-start` and `stack-bottom-end` look: each layer moves 7 % of the tile size outwards and down and gets 5 % smaller. Three stacked tiles are visible per end; the ones behind fade out.
- Connection lines to stacked tiles fade per layer, from front to back. All connected tiles hidden behind a stack share a single faintest line: solid if any of them inherits, otherwise dotted; without hidden connections there is no line.

## Re-ordering

Connected children and the siblings in the middle row carry a medium `reorder` `ActionButton` (`tabler:grip-horizontal`) centred on their bottom edge. Only dragging this handle re-orders; dragging anywhere else scrolls the row.

While a tile is lifted, it follows the pointer and keeps its connection line. A secondary-coloured landing line marks the gap between two tiles where it will land; it is hidden when the drop would not change the order. Holding the tile near either end of the row scrolls the row. With the handle focused, the left and right arrow keys move the tile by one position. A moved child lands directly before the shown child that follows it, or directly after the last shown child; children hidden by a selector or filter keep their place relative to the shown ones.

## Persistence

Every entity carries its links to parents and children: list pages request their snapshots with `include=hierarchies`, and own connections (`true`) read with `request-access-data`, which delivers both directions on unscoped connections. Namespaces transfer no collection on connect, so own connections request it with a `read` without an id on every connect, including reconnects. The dialog merges the links of all instances and removes duplicates.
Instances scoped to a parent (`parentId`) only hold that parent's tree. For those, the passed `socketio` included, the dialog opens its own unscoped instance of the type and disconnects it on close.
Connecting, disconnecting, changing label or inheritance and re-ordering go through the Socket.IO instance of the child's type (`link`, `unlink`, `changeLink`, `move`), with explicit parent and child identifiers. A re-order changes the local order at once and sends the same placement as `move`: `before` the shown child that now follows, or `after` the last shown child. Anchoring to a shown neighbour gives the backend the same full order as the local one, hidden children included; the `moved` status then re-reads the affected entities. The link statuses reach every instance holding one of the ends, including changes by other users; see the [data-transfer contract](../../architecture/data-transfer/internal/rest-snapshot-incremental-socketio.md).

### Pending entities

A `resourceId` with the `new_*` prefix belongs to an entity that is not saved yet. The dialog takes it from the `pendingEntities` of the passed `socketio`, or from its `submittedEntities` while the create is in flight. Connecting, disconnecting and changing label or inheritance only change its pending hierarchies in that instance (`addPendingHierarchy`, `removePendingHierarchy`); new children get the next `order`, and re-ordering changes only the pending order. The hierarchies are created together with the entity; see the [data-transfer contract](../../architecture/data-transfer/internal/rest-snapshot-incremental-socketio.md). Under a connected parent, the middle row shows the parent's saved children with the pending entity last, where the backend appends it on save. The middle row cannot be re-ordered until the entity is saved.

Presentations, Texts and Numbers send their pending hierarchies with `submit`. Files are uploaded through REST, so `AddEntityCard` sends their pending shares and connections with each upload; the File, its shares and its connections are stored all or nothing. In a File form, the Connections section sets the connections common to all new files. The Connect button of a single new file in the file list opens the dialog for that file; its connections add to the common ones.
