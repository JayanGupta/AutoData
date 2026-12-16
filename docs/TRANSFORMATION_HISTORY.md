# Structured cleaning history

Cleaning still uses the existing preview, apply and undo workflow. The history
endpoint (`GET /api/datasets/{id}/cleaning`) retains `steps`, `length`, and each
step's `description` and zero-based `step`. It adds a nullable `transformation`.

For newly applied steps, transformation schema version 1 contains:

| Field | Meaning |
| --- | --- |
| `schema_version` | Version of this metadata format, currently 1 |
| `operation`, `operation_version` | Registry action name and its semantics version, currently 1 |
| `parameters` | Parameters with function defaults included, copied independently of the caller |
| `resolved_parameters` | Computed fill values, including the numeric mean or median used |
| `input_revision`, `output_revision` | Dataset revisions immediately before and after application |
| `applied_at` | UTC timestamp when the applied record was created |
| `duration_ms` | Transformation and analysis time before metadata creation; excludes persistence |
| `summary` | Preview counts and schema changes, excluding example rows and description |

Parameters and fill values can themselves contain user data. History belongs to
the dataset's existing workspace and follows its storage and session lifetime.

Previewing, rejected operations and stale-revision requests do not append a step.
A successful no-op retains the existing behavior of creating a history entry;
its summary has `changed: false`. Undo removes the latest active history entry
and restores its snapshot. Persistence failure rolls back the in-memory change,
including its metadata. Structured snapshot revisions survive session reload.

SQLite initialization adds a nullable `transformation` column to
`session_history`. The migration is additive and idempotent. Existing rows remain
undoable and return `transformation: null`; descriptions are never parsed to
invent missing parameters. Mixed legacy and structured histories are supported.

This release records lineage; it does not provide recipe import, export or replay.
Before changing an operation's semantics, introduce the corresponding operation
version policy for future replay consumers.

Column-only operations preserve indexes until preview comparison completes.
Applied dataset snapshots are then normalized to a zero-based index as before.
Preview row numbers refer to the current dataset, not permanent upload row IDs.
