# Internal VisualEditor provider

Imported from [wikidebates-veforall](https://github.com/wikidebates/wikidebates-veforall/tree/87ce2e44c73cf14f2602bec24dcacd30c7d8488c), exactly the gitlink pinned by the Farm when the migration started. Original authors and GPL-2.0-or-later license are retained; see README and the parent COPYING file.

The existing ext.veforall.* ResourceLoader modules, PHP classes, API action, configuration variables, toolbar hooks, JavaScript interfaces and translation keys are preserved. PageForms registers them when VisualEditor is loaded and the standalone VEForAll extension is not. The standalone provider takes precedence when both extensions are configured, so the first rollout does not require simultaneous changes to LocalSettings.php.

No separate extension is loaded from this directory. The old gitlink is retained temporarily for rollback and will be removed only after testing the internal provider on both production wikis. Do not remove VisualEditor.

Deployment sequence:

1. Deploy this compatible Farm revision with existing configuration.
2. Remove only wfLoadExtension( 'VEForAll' ); from the private configuration of each wiki, and test actual forms under Vector and Minerva.
3. After successful verification, remove the old gitlink, CI checkout references and coordinated-deployment component. If necessary, remove the retired slug from DEPLOYMENT_COMPONENTS while retaining the other values.

During step 2, restoring the original wfLoadExtension line switches back to the pinned standalone provider without changing code.
