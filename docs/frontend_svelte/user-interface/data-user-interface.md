# Data user interface

This page describes how the [frontend_svelte](../../../frontend_svelte/) app presents and edits data entities. The data model and the REST and Socket.IO contracts are described in the [data-model architecture](../../architecture/data-models/README.md).

## Common patterns

These patterns are shared, or are meant to be shared, by all entity types.

### Action buttons

`ActionButton` is the single source of the action button look. It renders one button of a kind (`preview`, `edit`, `connect`, `disconnect`, `reorder`, `share`, `inherit`, `inherited`, `delete`) with its icon, accessible name and colour. A toggling action uses a pair of kinds, such as `connect`/`disconnect` or `inherit`/`inherited`. Its `position` (`single`, `first`, `middle`, `last`) rounds the outer corners of a joined row, and `positionOf(index, count)` computes it. Its `size` is `small` (default, `btn-sm`), `medium` (`btn-md`) or `large` (`btn-lg`). All other button attributes, such as `onclick` or `disabled`, pass through.

- `ActionButtons` builds a row of `ActionButton`s from the user's access right on a stored entity: Edit with Own or Write access (when the entity type has a setup page), Connect with Own, Write or Connect access, Share and Delete with Own access. It owns the share menu, the connect dialog and the Socket.IO delete. The connect modal mounts the [connection dialog](./connection-dialog.md) only while it is open.
- Components without stored access rights, such as the staged `FileList`, place `ActionButton`s directly inside a `join` row and wire their own callbacks.

### Overview tables

The first column of an overview table shows the entity's id badge and its name, content, value or slug as plain text, not as a link. Only the Edit action button opens an entity's detail page. The Presentation and File tables start the first column with a single `preview` action button (eye icon): for a Presentation it opens the presentation itself, for a File it opens the [file preview](#preview). The Texts and Numbers sections on detail pages follow the same rule.

The shared setup card (`AddEntityCard`) shows Delete only when the user has Own access according to the entity's Socket.IO access-right state.

### Category badge

`CategoryBadge` shows the category of one item and opens an inline input on click. Enter or leaving the field saves, Escape cancels. The input is drawn inside the same badge with a secondary border, so the badge keeps its height and the surrounding layout does not move. Its `size` is `small` (`badge-sm`), `medium` (`badge-md`) or `large` (default, `badge-lg`). In narrow places the displayed value is truncated with an ellipsis.

| State | Look |
| --- | --- |
| Has a category (own or shared) | secondary-container badge with the value |
| No category | dashed outline badge, "Add category" |
| Not kebab-case | `badge-error`, "(invalid)" in its accessible name; the input sets `aria-invalid` while typing |

When a form has a shared category, every item without its own category shows the shared value, with the same look. Editing an item gives it its own category, which no longer follows the shared one; to have none, the user clears the text. There is no reset or remove button. With `alwaysEditing`, the badge is a permanent input that writes every keystroke; the form's shared category uses it with the placeholder "Add category to all". Categories are validated with the shared [`isKebabCase`](../../../frontend_svelte/src/lib/entities.ts) helper; invalid values block saving, and empty optional categories are sent as null.

The File setup uses `CategoryBadge`; the [connection dialog](./connection-dialog.md) shows it read-only on its tiles.

### Label badge

A label is the name of a child within one parent. It belongs to the parent–child relationship, not to the child, and is sent separately from the resource payload. Labels start empty, must be kebab-case and must be unique per parent–child link. Tables of linked children show the label for the current parent, or `—` when the relationship has none.

The planned label badge is a neutral, square-cornered badge with a tag icon, so it looks different from the rounded category badge. It gets its own place in a row, because label and category are unrelated.

The [connection dialog](./connection-dialog.md) edits the label and the access inheritance of each parent–child relationship on its connection line. **TBD:** Setting the label when copying existing resources.

## Presentation

The protected Presentation overview defaults to Table; Preview, Grid and List are placeholders. The setup form edits Slug, Source, Questions, Links, Files and Access. The `[id]` page shows the linked Texts and Numbers in their own sections.

## Text

The Text overview defaults to Table. The setup form edits Content, Category, Label (when the parent is known), Confidential, Language and Access. Language selection is not implemented yet; new Texts default to English.

## Number

The Number overview defaults to Table. The setup form edits Value, Category, Label (when the parent is known) and Access, and can add several Numbers at once.

## Link

Links have no pages of their own yet. They are created and attached under a parent Text over the `/link` Socket.IO namespace.

## File

The protected `/file/setup` and `/file/setup/[id]` pages manage Files. The File overview defaults to Table; Preview, Grid and List are placeholders. The setup forms do not set a language for new Files or change an existing language.

### Sources

The source tabs (Upload, Audio, Picture, Video) add local selections and completed captures to one staged list. Leaving a capture tab stops its camera or microphone and discards any unfinished recording. `MediaCapture` adds a capture straight to the list by default. With `preview` set, the user can review it first and then discard it, record again, or send it to the list.

### Staged file list

`FileList` shows one row per staged or stored file:

- A thumbnail or type icon on the left opens a preview for images, audio, video and PDFs.
- The file name, with the size below it, is on the left; the media type is not shown. A progress bar or an error message appears below only during or after an upload.
- `ActionButton`s on the right: Edit renames the file inline (Enter keeps the new name, Escape restores the old one). Connect opens a dialog for the file's own connections; it appears for each of several new files when the user may connect, and its content is not implemented yet. Share opens the file's own access menu (see below). Delete appears only for local files, such as new selections, captures or a pending replacement, and removes them from the list. All are disabled during the upload.
- On the overview, the [category badge](#category-badge) sits underneath the action buttons. The shared category input sits above Access in the form. The [label badge](#label-badge) will follow.

With several new files, the form's Category, Connections and Access sections are titled "Common Category", "Common Connections" and "Common Access" and apply to every file. When a single stored File is edited, the titles drop "Common". The Connections section holds the [connection dialog](./connection-dialog.md) for users who may link.

Each staged file is a pending File entity in the page's `EntityContainer` (the Socket.IO instance), with its own `new_` id, name and category, next to the pending draft that holds the common values. Its Share menu lists the same identities through `ShareItem`s with an `onshare` callback. Until its first change, a file follows Common Access. The first change copies the common policies into pending access policies under the file's `new_` id; from then on these replace Common Access for that file, including removals. When a file has its own access, its Share menu offers "Use common access", which discards them. Removing a file, clearing the list or a successful upload removes its pending entity and policies (`removePending`).

Until each staged file has its own label, setting a label limits the form to one file.

### Preview

`FilePreview` is the shared preview dialog for images, audio, video and PDFs. `canPreview(mediaType)` tells whether a media type can be previewed. `FileList` opens it from a thumbnail, and the File overview table opens it from the eye button, which is disabled for other media types. Local files are previewed from an object URL. Stored images, audio and video are loaded from the content endpoint (`fileContentUrl`). The backend serves stored PDFs as downloads, so they are previewed from an in-memory copy.

### Saving

Save uploads each staged file as a separate File through the SvelteKit `/api/files` proxy. `XMLHttpRequest` reports per-file progress. Each created File then receives its own pending access policies, or the common access if it has none.

On the detail page the list holds the stored File. One new upload or capture replaces its content through `PUT /api/files/[id]/content`; the media type may change. Name and category are saved over Socket.IO.

## Group

Groups are identities, not resources, and are managed under the protected `/identities` pages over the `/group` Socket.IO namespace. They do not use the setup pages, `AddEntityCard` or the shared action buttons yet.

### All identities

`/identities/all` lists the Ueber-Groups the current user belongs to as an accordion. Each one shows its description and its child groups. Create Ueber Group opens a dialog with Name and Description. The info button opens the group page; administrators can also delete an Ueber-Group.

### Group page

`/identities/group/[groupId]` shows one Ueber-Group or Group:

- **Header:** the name with its id badge and the description. Edit switches both to inputs, and Update saves them. Add Group and Add User jump to the sections below. Administrators can delete the group.
- **Groups and Users in ‹name›:** the linked child groups and users. Each `IdentityListItem` has an info button to its own group page, Unlink, and Remove, which deletes the group.
- **Add group:** a new-group card with Name, Description, Label, Inherit rights and Add multiple groups. The label is optional, kebab-case and unique among the parent's groups. With multiple groups, the names get the suffix `_N` and the labels `-N` for each number in the chosen range. Beside it, the existing unlinked groups are listed; clicking one links it to this group, with inherited rights if the switch is on.
- **Add user:** administrators see the Microsoft users of the app. Adding a user to a group is not implemented yet.

Child groups are Groups with the category `group`.
