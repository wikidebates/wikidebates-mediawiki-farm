#!/usr/bin/env bash
# Full HTTP/browser test. Disposable checkout only: never use production data.
set -euo pipefail
if [[ "${CI:-}" != true || "${GITHUB_ACTIONS:-}" != true ]]; then
	echo "Refusing to install a disposable wiki outside GitHub Actions." >&2
	exit 2
fi
root="$PWD"
config="$(mktemp -d)"
artifacts="${PF_ARTIFACT_DIR:-$config/artifacts}"
mkdir -p "$config/cache" "$artifacts"
server_pid=''
cleanup() {
	if [[ -n "$server_pid" ]]; then
		kill "$server_pid" 2>/dev/null || true
	fi
	rm -rf "$config"
}
trap cleanup EXIT
composer install --no-interaction --prefer-dist --no-progress
php maintenance/run.php install \
	--confpath "$config" \
	--dbtype sqlite \
	--dbpath "$config" \
	--dbname pf_rendered_ci \
	--server http://127.0.0.1:8765 \
	--scriptpath '' \
	--lang en \
	--pass 'Disposable-CI-Password-2026' \
	'PageForms rendered CI' Admin
cat >> "$config/LocalSettings.php" <<'PHP'
$wgMainCacheType = CACHE_NONE;
$wgParserCacheType = CACHE_NONE;
$wgMessageCacheType = CACHE_NONE;
$wgJobRunRate = 0;
$wgVectorResponsive = true;
$wgPageFormsHeightForMinimizingInstances = -1;
$wgGroupPermissions['*']['edit'] = true;
wfLoadExtension( 'VisualEditor' );
wfLoadExtension( 'PageFormsWikidebates' );
// Test the real opt-in server configuration, scoped to the disposable form.
$wgHooks['BeforePageDisplay'][] = static function ( $out ) {
	if ( $out->getTitle()->isSpecial( 'FormEdit' ) && $out->getRequest()->getText( 'form' ) === 'PFNetSummary' ) {
		$fr = $out->getRequest()->getText( 'uselang' ) === 'fr';
		$out->addJsConfigVars( 'wgPageFormsNetSummary', [
			'section' => $fr ? 'Éléments' : 'Items',
			'rules' => [
				[
					'id' => 'items',
					'kind' => 'instances',
					'selector' => '.multipleTemplateList[data-pf-template="PFLayoutItem"]',
					'label' => $fr ? 'la liste' : 'the list',
					'keySelector' => '[name$="[Name]"]',
					'labelSelector' => '[name$="[Name]"]',
					'showValues' => true,
					'replaceKey' => true,
					'replaceSingle' => true
				]
			]
		] );
	}
};
PHP
# Exercise the existing configuration and the internal provider independently.
case "${PF_VE_PROVIDER:-internal}" in
	internal)
		;;
	standalone)
		test -f extensions/VEForAll/extension.json
		printf '%s\n' "wfLoadExtension( 'VEForAll' );" >> "$config/LocalSettings.php"
		;;
	*)
		echo "Unsupported visual editor provider" >&2
		exit 2
		;;
esac
export PF_VE_PROVIDER="${PF_VE_PROVIDER:-internal}"
case "${PF_TEST_SKIN:-vector-2022}" in
	vector-2022)
		cat >> "$config/LocalSettings.php" <<'PHP'
$wgDefaultSkin = 'vector-2022';
wfLoadSkin( 'Vector' );
PHP
		;;
	minerva)
		# The private fork's runner must supply its pinned skin locally.
		test -f skins/MinervaNeue/skin.json
		test -f extensions/MobileFrontend/extension.json
		cat >> "$config/LocalSettings.php" <<'PHP'
$wgDefaultSkin = 'minerva';
wfLoadExtension( 'MobileFrontend' );
wfLoadSkin( 'MinervaNeue' );
PHP
		;;
	*)
		echo "Unsupported test skin" >&2
		exit 2
		;;
esac
export MW_CONFIG_FILE="$config/LocalSettings.php"
php maintenance/run.php update --quick

# Actual form printer and wikitext parser, not hand-authored HTML.
printf '%s\n' '{{{Name|}}} {{{Text|}}}' |
	php maintenance/run.php edit 'Template:PFLayoutItem'
cat <<'WIKI' | php maintenance/run.php edit 'Form:PFLayout'
{{{for template|PFLayoutItem|multiple}}}
{| class="formtable"
! Name
| {{{field|Name|input type=text}}}
|-
! Text
| {{{field|Text|input type=textarea|rows=3}}}
|-
! Avertissements
| {{{field|Warnings|input type=checkboxes|values=Sous-partie trop longue,À développer,Peu claire,Partisane,Références manquantes,Style à revoir}}}
|}
{{{end template}}}
{{{standard input|save}}}
{{{standard input|preview}}}
WIKI
cat <<'WIKI' | php maintenance/run.php edit 'PFLayoutTarget'
{{PFLayoutItem|Name=First|Text=First text}}
{{PFLayoutItem|Name=Second|Text=Second text}}
{{PFLayoutItem|Name=Third|Text=Third text}}
WIKI

# Separate targets for actual draft publication tests (do not modify the layout fixture).
for target in PFDraftTargetDesktop PFDraftTargetMobile; do
	printf '%s\n' '{{PFLayoutItem|Name=Draft fixture|Text=Published text}}' |
		php maintenance/run.php edit "$target"
done

# An independent real form and persisted pages for generated edit summaries.
cat <<'WIKI' | php maintenance/run.php edit 'Form:PFNetSummary'
{{{for template|PFLayoutItem|multiple}}}
{| class="formtable"
! Name
| {{{field|Name|input type=text}}}
|-
! Text
| {{{field|Text|input type=textarea|rows=3}}}
|}
{{{end template}}}
{{{standard input|summary}}}
{{{standard input|save}}}
{{{standard input|preview}}}
WIKI
for target in PFSummaryTargetDesktop PFSummaryTargetMobile; do
	cat <<'WIKI' | php maintenance/run.php edit "$target"
{{PFLayoutItem|Name=First|Text=First text}}
{{PFLayoutItem|Name=Second|Text=Second text}}
{{PFLayoutItem|Name=Third|Text=Third text}}
WIKI
done

# Actual repeated help markup, including the original SMW-compatible call.
cat <<'WIKI' | php maintenance/run.php edit 'Form:PFNativeInfo'
{{{for template|PFLayoutItem|multiple}}}
{| class="formtable"
! Name {{#pfinfo:Read [[Main Page|the guide]] and ''examples''|note|max-width=280}}
| {{{field|Name|input type=text}}}
|-
! Text {{#info:Legacy help|warning}}
| {{{field|Text|input type=textarea|rows=3}}}
|}
{{{end template}}}
{{{standard input|save}}}
WIKI

# Actual VE-enabled Page Forms field, with an independent publication target.
cat <<'WIKI' | php maintenance/run.php edit 'Form:PFVisualEditor'
{{{for template|PFLayoutItem}}}
{| class="formtable"
! Name
| {{{field|Name|input type=text}}}
|-
! Text
| {{{field|Text|input type=textarea|editor=visualeditor|rows=3}}}
|}
{{{end template}}}
{{{standard input|save}}}
WIKI
for target in PFVisualTargetDesktop PFVisualTargetMobile; do
	printf '%s\n' '{{PFLayoutItem|Name=Editor fixture|Text=Initial editor text}}' |
		php maintenance/run.php edit "$target"
done

# Keep the server bound to loopback; no deployment or production access.
php -S 127.0.0.1:8765 -t "$root" > "$artifacts/server.log" 2>&1 &
server_pid=$!
for attempt in $(seq 1 60); do
	if curl --fail --silent 'http://127.0.0.1:8765/api.php?action=query&meta=siteinfo&format=json' > "$config/siteinfo.json"; then
		break
	fi
	sleep 1
done
python3 - "$config/siteinfo.json" <<'PY'
import json
import sys
with open(sys.argv[1]) as source:
	assert 'query' in json.load(source), 'Disposable MediaWiki did not start'
PY
export PF_TEST_ORIGIN=http://127.0.0.1:8765
export PF_ARTIFACT_DIR="$artifacts"
export CHROMIUM="${CHROMIUM:-$(command -v google-chrome || command -v chromium || true)}"
"${PF_BROWSER_PYTHON:-python3}" extensions/PageFormsWikidebates/tests/browser/rendered-form.py
