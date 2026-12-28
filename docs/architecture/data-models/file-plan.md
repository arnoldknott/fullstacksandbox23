# File resource

This document describes the File resource contract implemented alongside the
[Text, Number, and Link contracts](recursive-text-number-plan.md). The existing
[DemoFile model](../../../backend/src/models/demo_file.py) remains available
until its consumers are replaced.

Use the generic `data.py` modules at each backend layer described in
[source organization](recursive-text-number-plan.md#source-organization).
DemoFile has no stored data to migrate. Keep its modules available until its
consumers are replaced, then remove them.

## Resource model

Use one Resource model, `File`, rather than separate models for pictures, audio,
video, and documents.

| Model | Attributes |
| --- | --- |
| `File` | Required display filename `name`; server-detected `media_type`; server-calculated byte `size`; nullable `category` and `language`, defaulting to null |

- `category` follows the Text and Number rules: lowercase ASCII letters, digits,
  and hyphens (`^[a-z0-9-]+$`), freely chosen by the frontend, not unique, and
  not an access control.
- `language` accepts alpha-2 language codes, like Text.
- `name` allows duplicates and is not used for storage.
- `media_type` and `size` are read-only for clients: they are not part of the
  Create or Update schemas, so submitted values are rejected like other extra
  fields. Only the backend's finalise step sets them; see [media type](#media-type) and
  [finalise step](#finalise-step-and-locking). Persisting `size` avoids one
  filesystem lookup per file over the network share when listing files.
- `creation_date` and `last_modified_date` stay derived from the access log, as
  for all resources: a byte upload or replacement writes a successful `write`
  access-log entry, so it updates `last_modified_date`.
- File bytes are not encrypted by the application. They rely on the storage
  service's encryption at rest and on HTTPS in transit.

## Hierarchy, labels, and creation

Reuse the shared resource hierarchy, cycle prevention, ordering, and
relationship labels. Labels on File relationships follow the same rules as
Text, Number, and Link: optional, per parent, and unique among a parent's
labeled children of the same concrete type.

Allowed edges after this plan, including the Link change:

```text
Presentation → Text | Number | File
Text         → Text | Number | Link | File
Number       → Text | Number | File
Link         → File
File         → Text | Number | Link | File
```

Text children can supply captions, descriptions, and discussion; Number children
can represent counts such as likes or downloads; File children can hold derived
files such as thumbnails. The frontend defines their meaning. Atomic counter
updates and vote rules require explicit behavior; the hierarchy does not supply
them.

Apply existing parent-link, row-access, and bounded-read contracts. File reads
expose readable children in `text_children`, `number_children`, `link_children`,
and `file_children`, and parents in the matching `*_parents` relationships.

Authenticated callers can create standalone Files.
Public creation is not allowed (`allow_public_create=False`): anonymous REST
uploads and anonymous Socket.IO metadata submissions are rejected. Public read
access through access policies remains available. Revisit anonymous uploads only
together with quotas or rate limits and a moderation path for abusive content.

## Interfaces

### REST

REST under `/api/v1/file` supports the Text/Number/Link collection, identifier,
parent-filtered snapshot, label lookup, update, and deletion operations for
metadata. Byte transfer uses REST only:

- Upload (create): stream the raw request body, not multipart. The client sends
  the display name as the `name` query parameter, plus the optional parent and
  relationship label. The optional `access-policies` and `hierarchies` query
  parameters carry JSON lists in the Socket.IO `submit` format; the client's
  `new_*` identifier, sent as `submitted-id`, marks the new File in them. The
  File, its policies, and its links are stored all or nothing, together with the
  bytes.
- Replace bytes: stream the raw request body to the identifier's content
  endpoint.
- Download: stream the bytes from the identifier's content endpoint after the
  usual `read` check.

Downloads support HTTP Range requests (`Range` → `206 Partial Content` with
`Content-Range`, and `Accept-Ranges: bytes`) for every file, using Starlette's
`FileResponse`. Browsers need ranges to play and seek audio and video, but the
mechanism is independent of the media type, so the backend stays generic.
Handling ranges only in the frontend proxy would mean transferring the whole
file from the backend for every seek.

Downloads also send an `ETag` and `Cache-Control: private, no-cache`, because
the files are access-controlled and their bytes can be replaced under the same
identifier. Clients revalidate and receive `304 Not Modified` when the bytes are
unchanged.

The metadata and byte-transfer paths are `/api/v1/file` and
`/api/v1/file/{file_id}/content`. The frontend proxy uses `/api/files` and
`/api/files/{fileId}/content`; first-party query parameters use kebab case.

Read uploads with FastAPI's `request.stream()` and write each chunk directly to
the partial file. Do not use `UploadFile`: its multipart parser first copies the
whole upload to a temporary file in the container, which doubles the disk writes
and needs local disk for the whole file. The upload's declared `Content-Type` is
not trusted.

Do not introduce a new application-level upload-size limit in the backend.
Infrastructure limits and finite storage still apply.

### Socket.IO

The `/file` namespace provides the established read, subscribe, submit, link,
unlink, delete, share, ordering, and incremental notification events for File
metadata only. Socket.IO never carries file bytes. Submissions can change
metadata such as `name`, `category`, and `language`, not bytes or `media_type`.

A byte replacement emits the same `updated` notification as a metadata change,
with the new `media_type` and `size`. A client that receives a created, updated,
or linked File loads the bytes through REST, so files can still be pushed to a
client's screen. A File created through Socket.IO starts as an empty file;
clients upload its bytes through the REST content endpoint. The frontend chooses
a viewer from `media_type`.

### Frontend proxy and limits

The frontend scope is the proxy route only. Upload components and
media-type-specific viewers are decided separately.

The browser fetches and uploads bytes through a SvelteKit server route that
proxies the backend content endpoints:

- Identify the caller with the existing session: the `session_id` cookie or the
  `Authorization: Bearer <session id>` header, resolved in
  [hooks.server.ts](../../../frontend_svelte/src/hooks.server.ts). Pass it to the
  backend API wrapper, which attaches the cached access token server-side.
  Anonymous callers are forwarded without a token, so public read policies apply.
- Accept only a File identifier validated as a UUID and build the backend path
  server-side. Never forward arbitrary paths or URLs.
- Stream request and response bodies in both directions; do not buffer whole
  files in the SvelteKit server.
- Forward the `Range`, `If-Range`, and `If-None-Match` request headers, and pass
  back the status (`200`, `206`, `304`, or `416`) with the `Content-Range`,
  `Accept-Ranges`, `Content-Length`, `ETag`, `Cache-Control`, and
  [download headers](#download-headers) unchanged.
- Downloads use `GET` and must not change state. Uploads rely on the `SameSite`
  session cookie and SvelteKit's origin check.

Set `BODY_SIZE_LIMIT=2G` on the frontend container in the compose files and
[container apps](../../../infrastructure/containerApps.tf). The SvelteKit Node
adapter enforces this limit while streaming as well; its default is 512 KB. The
limit applies to every SvelteKit route, so it is finite rather than `Infinity`.
2 GB covers about 10 minutes of phone video at 1080p, including 60 frames per
second; 4K recordings need about `5G`. The Vite development server does not
enforce the limit, so verify uploads on stage. Also check the Azure Container
Apps ingress and request timeouts for large uploads on stage.

### Download headers

Files are served from the application's origin, so an uploaded HTML or SVG file
opened inline could run scripts with the application's permissions. Every
download sets:

- `Content-Type` from the server-detected `media_type`;
- `X-Content-Type-Options: nosniff`;
- `Content-Security-Policy: sandbox`;
- `Content-Disposition: attachment` with the display `name`, unless the media
  type is on an explicit inline allowlist (for example PNG, JPEG, GIF, WebP,
  audio, and video). SVG and HTML are never inline.

## Storage

Store bytes on the shared application data volume mounted at `/data`, in
`/data/appdata/files/<uuid>`.

- `<uuid>` is the File identifier in canonical lowercase, hyphenated form, with no
  extension. Never derive any part of a storage path from user input, so paths
  cannot escape the directory.
- Do not add a separate storage key while the identifier fully determines it.
- Do not expose physical storage paths as resource identifiers.
- Renaming the display `name` does not move bytes or change the identifier.
- The API and worker containers share the volume on purpose. In Azure it is an
  Azure Files share mounted over Server Message Block (SMB).

### Partial files and atomic rename

Each upload attempt writes its own partial file in the same directory:
`<uuid>.<attempt-uuid>.partial`, where the attempt identifier is random. Concurrent
attempts never collide. When two replacements of the same File run concurrently,
the later finalise wins.

Keeping partial files in the same directory as the final files keeps `os.replace`
on one filesystem. That makes the rename atomic: readers see either the complete
old file or the complete new file.

### Finalise step and locking

Coordinate byte and metadata changes with a PostgreSQL lock on the File's
database row, not with filesystem locks, which are unreliable on network shares.
Keep the lock short; never hold it or a database transaction while streaming an
upload.

1. Stream the body to the partial file without a lock or open transaction. An
   upload generates the File identifier before streaming.
2. `fsync` the partial file, then detect its media type.
3. In a short transaction holding the lock: create the File row with
   `media_type` and `size` (upload) or update them (replacement), create the
   submitted access policies and links (upload), write the `write` access-log
   entry, `os.replace` the partial file onto `<uuid>`, then commit.

Implement the finalise step as one reusable function for uploads, replacements,
and future derived files.

Failure ordering:

- Create: if any step or the commit fails, remove the final file. No File row,
  policy, or link remains.
- Replace: move the current bytes to `<uuid>.<attempt-uuid>.old`, move the new
  bytes into place, then commit. Delete the `.old` file after success; restore it
  if the commit fails.
- Delete: commit the database deletion first, then remove the bytes. Bytes left
  without a row are harmless; a row without bytes is a broken resource.

On the Azure Files share, replacing a file that is open for download may fail.
Retry briefly, then return `409 Conflict`; test this behavior on stage.

### Cleanup

- Each upload request removes its own partial file in a `finally` block on
  failure or client disconnect.
- Deleting a File removes `<uuid>` and any `<uuid>.*.partial` and `<uuid>.*.old`
  files after the database deletion commits.

TBD: Add a periodic sweep for leftovers after crashes. It removes partial and
`.old` files older than a threshold, and final files without a database row that
are older than the same threshold, so in-progress uploads are not affected. It
requires a scheduler such as Celery beat, which is not configured yet. Agree on
the threshold and scheduler before implementing it.

### Resumable uploads

TBD: Resumable uploads, for example with the [tus protocol](https://tus.io/),
can be added later without changing storage. tus reports the received byte count
from the partial file's size and appends further chunks, then calls the shared
finalise step. It additionally needs stored per-upload state (owner, expected
length, and expiry) and cleanup of expired uploads.

## Media type

Persist a server-detected `media_type`, not a value trusted from the filename
extension or the upload's declared content type. Both client-provided values can
be wrong, including after a user renames a file.

Detect formats with [python-magic](https://pypi.org/project/python-magic/)
([repository](https://github.com/ahupp/python-magic)), which wraps libmagic, the
library behind the Unix `file` command. Add Alpine's `libmagic` package to the
base stage of the [backend Dockerfile](../../../backend/Dockerfile); it includes
the signature database. Detection calls block, so run them with
`asyncio.to_thread` and do not share one `magic.Magic` instance across threads.

Detection is a classification aid, not proof that a file is valid, harmless, or
unambiguous. Text formats and files valid as multiple formats can be ambiguous.
Use `application/octet-stream` and attachment delivery when a specific safe
handling mode cannot be established. A detected media type alone must not enable
inline rendering; the download headers above apply.

Detect once on upload and again when bytes are replaced. Renaming `name` does not
change the detected media type. Treat unexpected detector failures as explicit
operational errors, distinct from an unidentified format.

libmagic reports every WebM file as `video/webm`. When the detection sample holds
the complete WebM track list and it contains only audio tracks, the backend stores
`audio/webm` instead, which matches browser audio recordings. Otherwise, including
when the track list is not inside the sample, `video/webm` stays.

Accepted risk: libmagic parses uploaded bytes inside the API process. It only
reads signature bytes; keep the package updated.

## Server-side file processing

Uploaded files are only written, read, and streamed; the backend never executes
them. Any processing that parses file contents beyond media-type detection, such
as thumbnails or transcoding, is a separate decision.

TBD: Run derived-file processing in a separate, isolated Celery worker without
database or secret access; its design is decided separately. File needs only
that the worker writes a partial file and that the existing worker calls the
shared finalise step and links the derived File as a child of its source.

## Focused validation

Run tests inside the dedicated test environment using existing tooling. Test the
backend through its exposed REST endpoints and Socket.IO events, plus focused
tests for the finalise and cleanup helpers. Cover:

- streamed upload with and without a parent and relationship label; byte
  replacement; download; metadata update; deletion of bytes and row;
- rejection of anonymous uploads and anonymous Socket.IO submissions;
  unauthenticated, unauthorized, and access-denied failures for every
  operation; public read access to downloads;
- `media_type` and `size` set by the backend, rejected when sent by clients, and
  updated on replacement; detection of the content rather than the declared
  type or extension; `application/octet-stream` for unidentified content;
- `last_modified_date` changing after a byte replacement, and the `updated`
  notification carrying the new metadata without bytes;
- download headers: `nosniff`, `sandbox`, `attachment` by default, inline only
  for allowlisted types, and never for SVG or HTML;
- Range requests (`206`, multiple seeks, `416` for unsatisfiable ranges),
  `ETag` revalidation with `304`, and a changed `ETag` after replacement;
- storage paths derived only from the identifier, partial files removed after
  failed or interrupted uploads, the create, replace, and delete failure
  ordering, and concurrent replacements of the same File;
- allowed and rejected edges, including `Link → File` and `File → File`; label
  uniqueness among File siblings; cycle prevention; bounded reads with
  `file_children`; snapshots, subscriptions, and incremental events;
- the frontend proxy: UUID validation, session-based identification, anonymous
  forwarding, streaming, and forwarding of range and caching headers and
  status codes.

Test fixtures remove the files they create in `/data/appdata/files`.

Leave models ready for the developer to generate the development migration using
the [existing migration workflow](../../postgres/README.md#schema-migration-workflow);
do not hand-author ordinary schema revisions.
