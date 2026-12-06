<?php

declare(strict_types=1);

use MediaWiki\CommentStore\CommentStoreComment;
use MediaWiki\Content\TextContent;
use MediaWiki\Content\WikitextContent;
use MediaWiki\Context\RequestContext;
use MediaWiki\Deferred\DeferredUpdates;
use MediaWiki\MediaWikiServices;
use MediaWiki\Parser\Parser;
use MediaWiki\Parser\ParserOptions;
use MediaWiki\Request\FauxRequest;
use MediaWiki\Revision\SlotRecord;
use MediaWiki\Title\Title;
use Wikimedia\Rdbms\IDBAccessObject;

require_once getenv( 'MW_INSTALL_PATH' ) . '/maintenance/Maintenance.php';
require_once __DIR__ . '/FullFormProbePatch.php';
require_once __DIR__ . '/ProbeDiagnostics.php';
require_once __DIR__ . '/SelectedCategoryLabelsReference.php';
require_once __DIR__ . '/SelectedCategoryLabelBenchmark.php';

/** Never run against production: all edits target a newly installed private database. */
final class LabCategoryForms extends Maintenance {
	private string $stage = 'bootstrap';
	private const A = 'WD lab Alpha (A)';
	private const B = "WD lab Beta's (B)";
	private const C = 'WD lab Titre ; séparé';
	private const D = 'WD lab Titre @@@ séparé';
	private const E = 'WD lab Missing (red link)';
	private const F = 'WD lab New (C)';
	private const SIBLING = 'WD lab Untouched sibling';
	private const LABEL = 'WD lab Shared label';
	private $services;
	private $user;
	private array $fixture;

	public function __construct() {
		parent::__construct();
		$this->addDescription( 'Disposable database full printer and revision integration.' );
		$this->addOption( 'lab-root', 'Private root of the newly installed lab.', true, true );
		$this->addOption( 'language', 'fr/en', true, true );
		$this->addOption( 'fixtures', 'Verified fixture JSON.', true, true );
		$this->addOption( 'role', 'seed, labels or numeric role index 0..3.', true, true );
	}

	private static function check( bool $ok, string $reason ): void {
		if ( !$ok ) { throw new RuntimeException( $reason ); }
	}

	private function emit( array $record ): void {
		$this->output( json_encode( $record, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES ) . "\n" );
	}

	private function guard(): void {
		global $wgDBtype, $wgDBname, $wgSQLiteDataDir, $wgDBserver, $wgDBuser, $wgServer, $wgSitename;
		$root = realpath( $this->getOption( 'lab-root' ) );
		$lang = $this->getOption( 'language' );
		self::check( $root !== false && ( fileperms( $root ) & 0077 ) === 0 &&
			str_starts_with( basename( $root ), 'wd-category-lab15.' ) &&
			in_array( $lang, [ 'fr', 'en' ], true ) && realpath( MW_INSTALL_PATH ) === $root . '/core' &&
			$wgDBname === 'wd_pf_lab_' . $lang &&
			$wgServer === 'http://127.0.0.1' && $wgSitename === 'WD category lab ' . $lang &&
			is_file( $root . '/lab-marker' ) && file_get_contents( $root . '/lab-marker' ) === "WD-CATEGORY-LAB-15B\n",
			'Unsafe or non-disposable configuration; no edits attempted.' );
		$backend = trim( (string)file_get_contents( $root . '/backend' ) );
		if ( $backend === 'sqlite' ) {
			self::check( $wgDBtype === 'sqlite' && is_string( $wgSQLiteDataDir ) &&
				realpath( $wgSQLiteDataDir ) === $root . '/' . $lang . '/db', 'Unexpected SQLite path.' );
		} else {
			self::check( $backend === 'mariadb' && $wgDBtype === 'mysql' &&
				$wgDBserver === 'localhost:' . $root . '/mysql.sock' && $wgDBuser === 'wd_pf_lab_' . $lang &&
				!is_link( $root . '/mysql.sock' ) && filetype( $root . '/mysql.sock' ) === 'socket' && is_dir( $root . '/mariadb-data' ),
				'Unexpected MariaDB socket or user.' );
			// Confirm the actual private server identity before any page edit.
			$db = MediaWikiServices::getInstance()->getConnectionProvider()->getPrimaryDatabase();
			$row = $db->query( 'SELECT @@datadir AS data_dir, @@socket AS socket_path, @@skip_networking AS network_off, DATABASE() AS db_name', __METHOD__ )->fetchObject();
			self::check( $row && realpath( $row->data_dir ) === $root . '/mariadb-data' &&
				$row->socket_path === $root . '/mysql.sock' && (int)$row->network_off === 1 &&
				$row->db_name === 'wd_pf_lab_' . $lang, 'Not the isolated database server.' );
		}
		self::check( MW_VERSION === '1.43.12' && PHP_VERSION_ID >= 80400 && PHP_VERSION_ID < 80500 &&
			defined( 'PF_VERSION' ) && PF_VERSION === '6.0.5' && defined( 'PF_NS_FORM' ) && PF_NS_FORM === 106,
			'Unexpected MediaWiki/PHP/Page Forms version.' );
		$this->services = MediaWikiServices::getInstance();
		self::check( $this->services->getContentLanguage()->getCode() === $lang &&
			!class_exists( 'SMW\\Services\\ServicesFactory' ) && !defined( 'SMW_VERSION' ), 'Wrong language or SMW loaded.' );
		$reflection = new ReflectionClass( PFFormField::class );
		self::check( realpath( $reflection->getFileName() ) === $root . '/core/extensions/PageFormsWikidebates/includes/PF_FormField.php',
			'Unexpected Page Forms path.' );
		$this->fixture = json_decode( file_get_contents( $this->getOption( 'fixtures' ) ), true, 512, JSON_THROW_ON_ERROR );
		self::check( $this->fixture['lang'] === $lang && count( $this->fixture['forms'] ) === 4, 'Invalid fixtures.' );
		$this->user = $this->services->getUserFactory()->newFromName( 'WDLabAdmin' );
		self::check( $this->user && $this->user->isRegistered(), 'Disposable admin not found.' );
	}

	private function save( Title $title, string $text ): int {
		$page = $this->services->getWikiPageFactory()->newFromTitle( $title );
		$updater = $page->newPageUpdater( $this->user );
		$updater->grabParentRevision();
		$updater->setContent( SlotRecord::MAIN, new WikitextContent( $text ) );
		$revision = $updater->saveRevision( CommentStoreComment::newUnsavedComment( 'Disposable lab fixture' ),
			$page->exists() ? EDIT_UPDATE : EDIT_NEW );
		self::check( $updater->wasSuccessful() && $revision && $updater->wasRevisionCreated(), 'Lab revision was not created.' );
		$this->services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
		DeferredUpdates::doUpdates();
		$this->services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
		return (int)$revision->getId();
	}

	private function seed(): void {
		$this->stage = 'seed';
		foreach ( $this->fixture['templates'] as $row ) {
			self::check( $row['namespace'] === NS_TEMPLATE && hash( 'sha256', $row['source'] ) === $row['sha256'], 'Template source changed.' );
			$this->save( Title::makeTitle( NS_TEMPLATE, $row['title'] ), $row['source'] );
		}
		// The two FR debate forms reference an unavailable, unused model.
		// Seed a minimal field declaration only; never claim parity for it.
		if ( $this->fixture['lang'] === 'fr' && $this->fixture['missing'] === [ 'Interlangue' ] ) {
			$this->save( Title::makeTitle( NS_TEMPLATE, 'Interlangue' ), '<noinclude>{{#template_params:|langue|page}}</noinclude>' );
		} else {
			self::check( $this->fixture['missing'] === [], 'Unexpected missing template.' );
		}
		foreach ( $this->fixture['forms'] as $form ) {
			$this->save( Title::makeTitle( PF_NS_FORM, $form['title'] ), '<includeonly>' . $form['source'] . '</includeonly>' );
		}
		foreach ( [ self::A, self::B, self::C, self::D, self::F, self::SIBLING ] as $title ) {
			$text = 'Synthetic argument. [[Category:Arguments]]';
			if ( in_array( $title, [ self::A, self::B ], true ) ) { $text .= '{{DISPLAYTITLE:' . self::LABEL . '}}'; }
			$this->save( Title::newFromText( $title ), $text );
		}
		for ( $i = 1; $i <= 110; $i++ ) {
			$this->save( Title::newFromText( sprintf( 'WD catalogue %03d', $i ) ), 'Synthetic filler. [[Category:Arguments]]' );
		}
		$titles = [ Title::newFromText( self::A ), Title::newFromText( self::B ) ];
		$props = $this->services->getPageProps()->getProperties( $titles, [ 'displaytitle' ] );
		foreach ( $titles as $title ) {
			self::check( isset( $props[$title->getArticleID()]['displaytitle'] ) &&
				strip_tags( $props[$title->getArticleID()]['displaytitle'] ) === self::LABEL, 'Actual displaytitle property missing.' );
		}
		$this->emit( [ 'type' => 'seed', 'language' => $this->fixture['lang'], 'argument_pages' => 116,
			'displaytitle_pages' => 2, 'missing_template_stub' => $this->fixture['missing'], 'completed' => true ] );
	}

	private function loadCandidate( bool $emitter ): array {
		$suffix = $emitter ? 'Emitter' : 'Decoder';
		$field = FullFormProbePatch::field( file_get_contents( ( new ReflectionClass( PFFormField::class ) )->getFileName() ), $emitter );
		$printer = FullFormProbePatch::printer( file_get_contents( ( new ReflectionClass( PFFormPrinter::class ) )->getFileName() ) );
		$fieldName = 'WDDeferredPFFormFieldProbe' . $suffix;
		$printerName = 'WDCategoryFormPrinter' . $suffix;
		$field = str_replace( 'WDDeferredPFFormFieldProbe', $fieldName, $field );
		$printer = str_replace( [ 'WDDeferredPFFormFieldProbe', 'WDCategoryFormPrinter' ], [ $fieldName, $printerName ], $printer );
		eval( substr( $field, 5 ) );
		eval( substr( $printer, 5 ) );
		return [ $fieldName, $printerName ];
	}

	private function form( array $classes, Title $title, string $source, string $definition, ?array $payload ): array {
		[ $field, $printer ] = $classes;
		$field::$wdTrace = array_fill_keys( array_keys( $field::$wdTrace ), 0 );
		$context = RequestContext::getMain();
		$context->setRequest( new FauxRequest( $payload ?? [], $payload !== null ) );
		$context->setTitle( $title );
		$context->setUser( $this->user );
		$GLOBALS['wgTitle'] = $title;
		$GLOBALS['wgUser'] = $this->user;
		$GLOBALS['wgRequest'] = $context->getRequest();
		$GLOBALS['wgOut'] = $context->getOutput();
		foreach ( [ 'wgPageFormsAutocompleteValues', 'wgPageFormsEmbeddedTemplates', 'wgPageFormsDependentFields', 'wgPageFormsShowOnSelect' ] as $global ) { $GLOBALS[$global] = []; }
		$context->getOutput()->enableOOUI();
		PFUtils::getParser()->startExternalParse( $title, ParserOptions::newFromUser( $this->user ), Parser::OT_HTML, true );
		$instance = new $printer();
		$start = hrtime( true );
		$out = $instance->formHTML( $definition, $payload !== null, true, null, $source,
			$title->getText(), null, $printer::CONTEXT_REGULAR, [], $this->user );
		self::check( is_string( $out[0] ?? null ) && is_string( $out[1] ?? null ), 'Unexpected printer return.' );
		return [ 'html' => $out[0], 'source' => $out[1], 'ms' => round( ( hrtime( true ) - $start ) / 1000000, 3 ), 'trace' => $field::$wdTrace ];
	}

	/** Model standard HTML successful controls; no browser JS or HTTP route here. */
	private static function extract( string $html, array $role ): array {
		$doc = new DOMDocument();
		$old = libxml_use_internal_errors( true );
		try {
			self::check( $doc->loadHTML( '<?xml encoding="UTF-8">' . $html, LIBXML_NONET ), 'Invalid form HTML.' );
			$xpath = new DOMXPath( $doc );
			$pairs = $selected = $labels = [];
			$targetPattern = '~^' . preg_quote( $role['child'], '~' ) . '\\[([^]]+)\\]\\[page\\]\\[\\]$~u';
			foreach ( $xpath->query( '//input[@name]|//select[@name]|//textarea[@name]' ) as $el ) {
				$name = $el->getAttribute( 'name' );
				if ( $name === '' || $el->hasAttribute( 'disabled' ) || preg_match( '/\\[num\\]/', $name ) ) { continue; }
				$tag = strtolower( $el->tagName );
				if ( $tag === 'select' ) {
					$values = $texts = [];
					foreach ( $el->getElementsByTagName( 'option' ) as $option ) {
						if ( $option->hasAttribute( 'selected' ) && !$option->hasAttribute( 'disabled' ) ) {
							$values[] = $option->hasAttribute( 'value' ) ? $option->getAttribute( 'value' ) : $option->textContent;
							$texts[] = $option->textContent;
						}
					}
					if ( !$values && !$el->hasAttribute( 'multiple' ) ) {
						foreach ( $el->getElementsByTagName( 'option' ) as $option ) {
							if ( !$option->hasAttribute( 'disabled' ) ) { $values[] = $option->hasAttribute( 'value' ) ? $option->getAttribute( 'value' ) : $option->textContent; break; }
						}
					}
					foreach ( $values as $v ) { $pairs[] = [ $name, $v ]; }
					if ( preg_match( $targetPattern, $name, $m ) ) {
						self::check( $el->getAttribute( 'data-wd-category-title' ) === 'v2' &&
							$el->getAttribute( 'autocompletedatatype' ) === 'category' && $el->getAttribute( 'maxvalues' ) === '1' &&
							$el->getAttribute( 'autocompletesettings' ) === 'Arguments,list,' . $role['delimiter'] && count( $values ) === 1,
							'Expected canonical single relation widget.' );
						$selected[$m[1]] = $values[0];
						$labels[$m[1]] = $texts[0];
					}
				} elseif ( $tag === 'textarea' ) { $pairs[] = [ $name, $el->textContent ]; }
				else {
					$type = strtolower( $el->getAttribute( 'type' ) );
					if ( in_array( $type, [ 'submit', 'button', 'reset', 'image', 'file' ], true ) ||
						( in_array( $type, [ 'checkbox', 'radio' ], true ) && !$el->hasAttribute( 'checked' ) ) ) { continue; }
					$pairs[] = [ $name, $el->getAttribute( 'value' ) ];
				}
			}
			self::check( count( $pairs ) < 900, 'Too many form controls for bounded serialization.' );
			parse_str( implode( '&', array_map( static fn ( array $pair ): string => rawurlencode( $pair[0] ) . '=' . rawurlencode( $pair[1] ), $pairs ) ), $payload );
			return [ $payload, $selected, $labels ];
		} finally { libxml_clear_errors(); libxml_use_internal_errors( $old ); }
	}

	private static function targetValues( string $source, string $child ): array {
		$pattern = '~\\{\\{\\s*' . preg_quote( $child, '~' ) . '\\s*\\|([^{}]*)\\}\\}~u';
		preg_match_all( $pattern, $source, $matches );
		$values = [];
		foreach ( $matches[1] as $body ) {
			self::check( preg_match( '~(?:^|\\|)\\s*page\\s*=([^|]*)~u', $body, $m ) === 1, 'Generated relation lost its page parameter.' );
			$values[] = trim( $m[1] );
		}
		return $values;
	}

	private function runRole( int $index ): void {
		$role = $this->fixture['forms'][$index];
		$lang = $this->fixture['lang'];
		$labelField = $lang === 'fr' ? 'titre-affiché' : 'displayed-title';
		$other = $this->fixture['forms'][$index ^ 1];
		$initial = [ self::A, self::B, $role['delimiter'] === ';' ? self::C : self::D, self::E ];
		$source = '{{' . $role['parent'] . "\n|" . ( $index < 2 ? ( $lang === 'fr' ? 'sujet' : 'topic' ) : ( $lang === 'fr' ? 'résumé' : 'summary' ) ) . "=WD lab retained text\n|" . $role['field'] . "=\n";
		foreach ( $initial as $i => $value ) {
			$source .= '{{' . $role['child'] . '|page=' . $value . '|' . $labelField . '=Relation label ' . $i . "}}\n";
		}
		$source .= '|' . $other['field'] . '={{' . $other['child'] . '|page=' . self::SIBLING . '|' . $labelField . "=Sibling label}}\n}}";
		$title = Title::newFromText( 'WD lab parent ' . $index );
		$this->stage = 'seed-role';
		$this->save( $title, $source );
		$this->stage = 'load-classes';
		foreach ( [ 'tokens' => PFTokensInput::class, 'combobox' => PFComboBoxInput::class ] as $kind => $class ) {
			$widget = file_get_contents( ( new ReflectionClass( $class ) )->getFileName() );
			eval( substr( DeferredCategoryPatch::probeWidget( ProtocolPatch::buildWidget( $widget, $kind ), $kind ), 5 ) );
		}
		$emitter = $this->loadCandidate( true );
		$decoder = $this->loadCandidate( false );
		$this->stage = 'render';
		$old = $this->form( $decoder, $title, $source, $role['source'], null );
		$new = $this->form( $emitter, $title, $source, $role['source'], null );
		self::check( $old['trace']['argument_catalogue_calls'] > 0 && $new['trace']['argument_catalogue_calls'] === 0 &&
			$new['trace']['forced'] === 0 && $new['trace']['deferred'] === $new['trace']['eligible'], 'Catalogue path mismatch.' );
		[ $payload, $selected, $labels ] = self::extract( $new['html'], $role );
		self::check( array_values( $selected ) === $initial, 'Rendered canonical names or order changed.' );
		self::check( str_contains( array_values( $labels )[0], self::LABEL ) && str_contains( array_values( $labels )[1], self::LABEL ) &&
			array_values( $labels )[0] !== array_values( $labels )[1], 'Actual distinct display labels not preserved.' );
		$key = str_replace( ' ', '_', $role['child'] );
		foreach ( $selected as $id => $value ) {
			self::check( ( $payload[$key][$id]['map_field']['page'] ?? null ) ===
				CategoryWireProtocol::pending( $value, 'tokens', $role['delimiter'], 1 ), 'Pending marker differs from rendered option.' );
		}
		$this->emit( [ 'type' => 'render', 'form' => $role['title'], 'delimiter' => $role['delimiter'], 'initial' => array_values( $selected ),
			'labels' => array_values( $labels ), 'reference' => $old['trace'], 'candidate' => $new['trace'], 'reference_ms' => $old['ms'], 'candidate_ms' => $new['ms'] ] );
		$this->stage = 'unchanged-submission';
		$unchanged = $this->form( $emitter, $title, $source, $role['source'], $payload );
		self::check( self::targetValues( $unchanged['source'], $role['child'] ) === $initial &&
			self::targetValues( $unchanged['source'], $other['child'] ) === [ self::SIBLING ], 'Untouched full submission changed relations.' );
		$this->emit( [ 'type' => 'unchanged', 'trace' => $unchanged['trace'], 'values' => $initial ] );
		$this->stage = 'changed-submission';
		$rows = $payload[$key];
		$ids = array_keys( $selected );
		// Preserve two original instances, reorder them, remove two and add one.
		$changed = $payload;
		$changed[$key] = [ $ids[1] => $rows[$ids[1]], $ids[0] => $rows[$ids[0]], '99b' => $rows[$ids[0]] ];
		$changed[$key]['99b']['page'] = [ self::F, 'is_list' => '1' ];
		$changed[$key]['99b']['map_field']['page'] = CategoryWireProtocol::READY;
		$changed[$key]['99b'][$labelField] = 'New relation label';
		$expected = [ self::B, self::A, self::F ];
		$accepted = $this->form( $emitter, $title, $source, $role['source'], $changed );
		$rollback = $this->form( $decoder, $title, $source, $role['source'], $changed );
		foreach ( [ $accepted, $rollback ] as $result ) {
			self::check( self::targetValues( $result['source'], $role['child'] ) === $expected &&
				self::targetValues( $result['source'], $other['child'] ) === [ self::SIBLING ] &&
				str_contains( $result['source'], 'WD lab retained text' ) && str_contains( $result['source'], 'New relation label' ), 'Changed submission lost page names, order, sibling or text.' );
		}
		self::check( $accepted['trace']['argument_catalogue_calls'] === 0 && $unchanged['trace']['argument_catalogue_calls'] === 0,
			'Candidate submission reloaded category.' );
		$this->emit( [ 'type' => 'changed', 'trace' => $accepted['trace'], 'rollback_trace' => $rollback['trace'], 'values' => $expected ] );
		$this->stage = 'incompatible-submission';
		foreach ( [ 'pending' => [ 'Wrong label', 'is_list' => '1' ], 'too-many' => [ self::A, self::B, 'is_list' => '1' ] ] as $mode => $values ) {
			$bad = $payload;
			$bad[$key][$ids[0]]['page'] = $values;
			if ( $mode === 'too-many' ) { $bad[$key][$ids[0]]['map_field']['page'] = CategoryWireProtocol::READY; }
			$refused = false;
			try { $this->form( $emitter, $title, $source, $role['source'], $bad ); }
			catch ( RuntimeException $e ) {
				$refused = str_contains( $e->getMessage(), $mode === 'pending' ? 'protocol mismatch' : 'Too many category values' );
				if ( !$refused ) { throw $e; }
			}
			self::check( $refused, 'Unsafe incompatible submission accepted.' );
			$this->emit( [ 'type' => 'refused', 'case' => $mode ] );
		}
		$this->stage = 'save-private-revision';
		// PageUpdater applies the MediaWiki pre-save transform, including line-ending
		// normalization and trailing whitespace removal. Allow only that native
		// normalization of our synthetic fixture, not arbitrary PST changes.
		$generated = $accepted['source'];
		$normalized = TextContent::normalizeLineEndings( $generated );
		$revision = $this->save( $title, $generated );
		$lookup = $this->services->getRevisionLookup();
		$read = $lookup->getRevisionByTitle( $title, 0, IDBAccessObject::READ_LATEST );
		$byId = $lookup->getRevisionById( $revision, IDBAccessObject::READ_LATEST );
		$text = $read?->getContent( SlotRecord::MAIN );
		$idText = $byId?->getContent( SlotRecord::MAIN );
		$actual = $text instanceof WikitextContent ? $text->getText() : null;
		$actualById = $idText instanceof WikitextContent ? $idText->getText() : null;
		$record = [ 'type' => 'revision-check', 'written_revision' => $revision,
			'latest_revision' => $read?->getId(), 'read_by_id_revision' => $byId?->getId(),
			'generated_bytes' => strlen( $generated ), 'normalized_bytes' => strlen( $normalized ),
			'saved_bytes' => $actual === null ? null : strlen( $actual ),
			'generated_sha256' => hash( 'sha256', $generated ), 'normalized_sha256' => hash( 'sha256', $normalized ),
			'saved_sha256' => $actual === null ? null : hash( 'sha256', $actual ),
			'normalization_changed' => $generated !== $normalized,
			'normalized_equal' => $actual === $normalized, 'by_id_equal' => $actualById === $normalized ];
		if ( $actual !== null && $actual !== $normalized ) {
			$offset = strspn( $normalized ^ $actual, "\0" );
			$record['first_difference_byte'] = $offset;
			$record['expected_hex'] = bin2hex( substr( $normalized, max( 0, $offset - 12 ), 48 ) );
			$record['actual_hex'] = bin2hex( substr( $actual, max( 0, $offset - 12 ), 48 ) );
		}
		$this->emit( $record );
		self::check( $read && (int)$read->getId() === $revision && $byId && (int)$byId->getId() === $revision,
			'Latest or direct revision ID differs from saved revision.' );
		self::check( $actual === $normalized && $actualById === $normalized,
			'Saved private revision differs beyond native line-ending normalization.' );
		self::check( self::targetValues( $actual, $role['child'] ) === $expected &&
			self::targetValues( $actual, $other['child'] ) === [ self::SIBLING ] &&
			str_contains( $actual, 'WD lab retained text' ) && str_contains( $actual, 'New relation label' ),
			'Saved private revision lost relation values or other text.' );
		$this->emit( [ 'type' => 'saved', 'revision' => $revision, 'sha256' => hash( 'sha256', $actual ), 'values' => $expected ] );
	}

	public function execute() {
		try {
			$this->guard();
			$role = $this->getOption( 'role' );
			if ( $role === 'seed' ) { $this->seed(); }
			elseif ( $role === 'labels' ) {
				$this->stage = 'selected-labels';
				RequestContext::getMain()->setUser( $this->user );
				RequestContext::getMain()->setTitle( Title::newFromText( 'WD catalogue 001' ) );
				SelectedCategoryLabelBenchmark::run(
					$this->services,
					fn ( Title $title, string $text ): int => $this->save( $title, $text ),
					fn ( array $record ) => $this->emit( $record )
				);
			}
			else { self::check( preg_match( '/^[0-3]$/D', $role ) === 1, 'Invalid role.' ); $this->runRole( (int)$role ); }
			$this->emit( [ 'type' => 'summary', 'completed' => true, 'production_writes' => false, 'http_submission' => false ] );
			return true;
		} catch ( Throwable $e ) {
			$this->emit( [ 'type' => 'error', 'stage' => $this->stage, 'exception' => get_class( $e ),
				'file' => basename( $e->getFile() ), 'line' => $e->getLine(), 'message' => $e->getMessage() ] );
			return false;
		}
	}
}

$maintClass = LabCategoryForms::class;
require_once RUN_MAINTENANCE_IF_MAIN;
