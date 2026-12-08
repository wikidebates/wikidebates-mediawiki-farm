# Internal VisualEditor provider

Imported from [wikidebates-veforall](https://github.com/wikidebates/wikidebates-veforall/tree/87ce2e44c73cf14f2602bec24dcacd30c7d8488c), exactly the gitlink pinned by the Farm when the migration started. Original authors and GPL-2.0-or-later license are retained; see README and the parent COPYING file.

The existing ext.veforall.* ResourceLoader modules, PHP classes, API action, configuration variables, toolbar hooks, JavaScript interfaces and translation keys are preserved. PageForms registers them when VisualEditor is loaded and the standalone VEForAll extension is not. Keeping these interface names avoids unnecessary consumer changes.

No separate extension is loaded from this directory. The old gitlink is removed after the reversible rollout in Farm #526. On all production wikis, keep VisualEditor and PageFormsWikidebates loaded and remove any standalone VEForAll load declaration. The integration deliberately retains the compatibility guard so that an explicitly restored standalone provider can take precedence during a controlled rollback; no separate provider is installed or loaded by default.

The Farm browser tests and combined extension tests now require the standalone extension to be absent. Remove the retired slug from DEPLOYMENT_COMPONENTS, preserving the other values. Valid old pilot/active entries for that slug are ignored by the coordinator. Do not remove VisualEditor.

Rollback after gitlink removal requires restoring the compatible Farm revision (or the exact old standalone provider) before restoring its load declaration. Do not re-enable a missing extension path.
