# Reviewed category form migration (staged, not authorized for production)

Four FR and four EN forms; exact literal field replacements from the final lab. No page edits in preview. The plan includes complete old/new sources and revision/page IDs; changes elsewhere in a form are retained only if the reviewed field remains exactly the same.

Apply requires approval of the backup SHA-256, an existing registered editor, all four current page snapshots, and exact phase-2 PHP/JS hashes. This is a conservative CLI filesystem check, not proof of HTTP workers having loaded the same code. Verify phase 1 on every runtime first, then phase 2, before executing any write. If the automatic-title integration changes a hash, review and update the allowlist rather than bypassing it.

A private journal records committed revision IDs immediately after each save. The four saves are not atomic; stop on the first failure. Restore only recorded, unchanged revisions using the original approved plan and approved journal SHA-256. A failure between a committed revision and journal persistence requires manual reconciliation against history before any retry. Restore keeps the decoder installed and never deletes revisions. Do not retry blindly after partial failure.

This package requires local PHP 8.4 / MediaWiki 1.43 integration validation before production apply or restore. It is not part of the production emitter PR.
