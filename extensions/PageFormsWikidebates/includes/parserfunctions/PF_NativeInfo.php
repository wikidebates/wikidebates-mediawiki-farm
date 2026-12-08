<?php

use MediaWiki\Html\Html;
use MediaWiki\Output\OutputPage;
use MediaWiki\Parser\Parser;
use MediaWiki\Parser\PPFrame;
use MediaWiki\Registration\ExtensionRegistry;
use Wikimedia\RemexHtml\HTMLData;
use Wikimedia\RemexHtml\Tokenizer\Attributes;
use Wikimedia\RemexHtml\Tokenizer\RelayTokenHandler;
use Wikimedia\RemexHtml\Tokenizer\Tokenizer;
use Wikimedia\RemexHtml\TreeBuilder\Dispatcher;
use Wikimedia\RemexHtml\TreeBuilder\NullTreeHandler;
use Wikimedia\RemexHtml\TreeBuilder\TreeBuilder;

/**
 * PageFormsWikidebates' presentation-only replacement for SMW #info.
 * The message still goes through MediaWiki's ordinary parser/sanitizer.
 */
final class PFNativeInfo {
	public const STYLES = 'ext.pageforms.nativeInfo.styles';
	private const PENDING = 'data-pf-info-pending';

	public static function register( Parser $parser ): void {
		$parser->setFunctionHook( 'pfinfo', [ self::class, 'render' ], Parser::SFH_OBJECT_ARGS );
		if ( !ExtensionRegistry::getInstance()->isLoaded( 'SemanticMediaWiki' ) ) {
			$parser->setFunctionHook( 'info', [ self::class, 'render' ], Parser::SFH_OBJECT_ARGS );
		}
	}

	public static function render( Parser $parser, PPFrame $frame, array $args ): string {
		$params = [];
		$position = 0;
		foreach ( $args as $arg ) {
			$value = trim( (string)$frame->expand( $arg ) );
			if ( preg_match( '/^(message|icon|max-width|theme)\s*=(.*)$/siD', $value, $match ) ) {
				$params[strtolower( $match[1] )] = trim( $match[2] );
			} elseif ( $position < 2 ) {
				$params[ [ 'message', 'icon' ][$position++] ] = $value;
			}
		}
		$message = $params['message'] ?? '';
		if ( $message === '' ) {
			return '';
		}
		$icon = strtolower( $params['icon'] ?? 'info' );
		if ( !in_array( $icon, [ 'info', 'note', 'warning', 'error' ], true ) ) {
			$icon = 'info';
		}
		$theme = strtolower( $params['theme'] ?? '' );
		$attrs = [
			'class' => 'pf-native-info wk-help-icon pf-info-' . $icon,
			self::PENDING => '1',
		];
		if ( in_array( $theme, [ 'square-border', 'square-border-light' ], true ) ) {
			$attrs['class'] .= ' pf-info-' . $theme;
		}
		$width = self::width( $params['max-width'] ?? '' );
		if ( $width !== null ) {
			$attrs['data-pf-info-width'] = $width;
		}
		// Ordinary wikitext output, not trusted raw HTML or a new parser.
		// IDs and interactive markup are assigned only after final form
		// assembly (including server-side repeated template instances).
		return Html::openElement( 'span', $attrs ) .
			'<span class="pf-native-info-content">' . $message . '</span></span>';
	}

	private static function width( string $value ): ?string {
		if ( !preg_match( '/^([0-9]{1,4}(?:\.[0-9]{1,2})?)(px|em|rem|%)?$/iD', trim( $value ), $m ) ||
			(float)$m[1] <= 0 ) {
			return null;
		}
		return $m[1] . strtolower( $m[2] ?? 'px' );
	}

	public static function onBeforePageDisplay( OutputPage $out ): void {
		$html = $out->getHTML();
		if ( !str_contains( $html, self::PENDING ) && !str_contains( $html, 'data-pf-info-popover' ) ) {
			return;
		}
		$enhanced = self::enhance( $html );
		if ( $enhanced !== $html ) {
			$out->clearHTML();
			$out->addHTML( $enhanced );
		}
		$out->addModuleStyles( self::STYLES );
	}

	/**
	 * Enhance already sanitized final HTML, not wikitext or saved revisions.
	 * Reuse the original panel bytes; do not duplicate help or reserialize
	 * unrelated content. No extra work on pages without the pending marker.
	 * Public so a fragment renderer can use the same presentation contract.
	 */
	public static function enhance( string $html ): string {
		if ( !str_contains( $html, self::PENDING ) || strlen( $html ) > 4194304 ||
			!class_exists( Tokenizer::class ) ) {
			return $html;
		}
		try {
			$index = new PFNativeInfoIndex();
			$tokenizer = new Tokenizer( $index, $html, [
				'ignoreErrors' => true, 'ignoreNulls' => true, 'skipPreprocess' => true,
			] );
			$tokenizer->execute( [ 'fragmentNamespace' => HTMLData::NS_HTML, 'fragmentName' => 'body' ] );
			$nodes = $index->nodes;
			$ids = [];
			foreach ( $nodes as $node ) {
				if ( isset( $node['attrs']['id'] ) ) {
					$ids[$node['attrs']['id']] = true;
				}
			}
			$prefix = 'pf-info-' . substr( hash( 'sha256', $html ), 0, 12 ) . '-';
			$serial = 0;
			$edits = [];
			foreach ( $nodes as $i => $node ) {
				if ( $node['name'] !== 'span' || $node['blocked'] || $node['end'] === null ||
					( $node['attrs'][self::PENDING] ?? '' ) !== '1' ||
					!self::hasClass( $node, 'pf-native-info' ) ) {
					continue;
				}
				// Skip nested info and malformed wrappers: the original
				// text remains visible instead of producing nested controls.
				$parent = $node['parent'];
				while ( $parent !== null && !self::hasClass( $nodes[$parent], 'pf-native-info' ) ) {
					$parent = $nodes[$parent]['parent'];
				}
				if ( $parent !== null || count( $node['children'] ) !== 1 ) {
					continue;
				}
				$panelId = $node['children'][0];
				$panel = $nodes[$panelId];
				if ( $panel['name'] !== 'span' || $panel['blocked'] || $panel['end'] === null ||
					isset( $panel['attrs']['id'] ) || isset( $panel['attrs']['popover'] ) ||
					!self::hasClass( $panel, 'pf-native-info-content' ) ) {
					continue;
				}
				$pending = $panel['children'];
				$nested = false;
				while ( $pending !== [] ) {
					$child = $nodes[array_pop( $pending )];
					if ( self::hasClass( $child, 'pf-native-info' ) ) {
						$nested = true;
						break;
					}
					foreach ( $child['children'] as $k ) {
						$pending[] = $k;
					}
				}
				if ( $nested ) {
					continue;
				}
				do {
					$id = $prefix . ++$serial;
				} while ( isset( $ids[$id] ) );
				$ids[$id] = true;
				$kind = 'info';
				$glyph = 'ⓘ';
				foreach ( [ 'note' => '?', 'warning' => '⚠', 'error' => '!' ] as $type => $symbol ) {
					if ( self::hasClass( $node, 'pf-info-' . $type ) ) {
						$kind = $type;
						$glyph = $symbol;
						break;
					}
				}
				$label = wfMessage( 'pf-native-info-' . $kind )->inContentLanguage()->text();
				$button = Html::element( 'button', [
					'type' => 'button',
					'class' => 'pf-native-info-trigger wk-native-help-trigger',
					'aria-label' => $label,
					'popovertarget' => $id,
				], $glyph );
				$attrs = $node['attrs'];
				unset( $attrs[self::PENDING], $attrs['data-pf-info-width'] );
				$panelAttrs = $panel['attrs'];
				$panelAttrs['id'] = $id;
				$panelAttrs['popover'] = 'auto';
				$panelAttrs['data-pf-info-popover'] = '1';
				// Shared, non-owning contract with the Wikidebates reader's
				// existing fragment ID scoper and CSS. No dependency on Core.
				$panelAttrs['data-wk-popover'] = 'help';
				$width = self::width( $node['attrs']['data-pf-info-width'] ?? '' );
				if ( $width !== null ) {
					$panelAttrs['style'] = 'max-width: min(' . $width . ', calc(100vw - 16px));';
				}
				$edits[] = [ $node['start'], $node['openEnd'] - $node['start'],
					'<span' . Html::expandAttributes( $attrs ) . '>' ];
				$edits[] = [ $panel['start'], $panel['openEnd'] - $panel['start'],
					$button . '<span' . Html::expandAttributes( $panelAttrs ) . '>' ];
			}
			usort( $edits, static fn ( $a, $b ) => $b[0] <=> $a[0] );
			$boundary = strlen( $html );
			$parts = [];
			foreach ( $edits as [ $start, $length, $replacement ] ) {
				if ( $start + $length > $boundary ) {
					return $html;
				}
				$parts[] = substr( $html, $start + $length, $boundary - $start - $length );
				$parts[] = $replacement;
				$boundary = $start;
			}
			if ( $parts === [] ) {
				return $html;
			}
			$parts[] = substr( $html, 0, $boundary );
			return implode( '', array_reverse( $parts ) );
		} catch ( \Throwable $e ) {
			wfDebugLog( 'PageForms', 'Native info enhancement failed: ' . get_class( $e ) );
			return $html;
		}
	}

	private static function hasClass( array $node, string $class ): bool {
		return in_array( $class, preg_split( '/\s+/', trim( $node['attrs']['class'] ?? '' ),
			-1, PREG_SPLIT_NO_EMPTY ), true );
	}
}

/** Internal byte ranges in already tidied markup; raw-text states use Remex. */
final class PFNativeInfoIndex extends RelayTokenHandler {
	public array $nodes = [];
	private array $stack = [];
	private const VOID = [ 'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
		'link', 'meta', 'param', 'source', 'track', 'wbr' ];
	private const BLOCKED = [ 'script', 'style', 'template', 'svg', 'math',
		'textarea', 'select', 'a', 'button', 'label', 'summary' ];

	public function __construct() {
		parent::__construct( new Dispatcher( new TreeBuilder( new NullTreeHandler(), [
			'ignoreErrors' => true, 'ignoreNulls' => true,
		] ) ) );
	}

	public function startTag( $name, Attributes $attrs, $selfClose, $sourceStart, $sourceLength ) {
		$this->nextHandler->startTag( $name, $attrs, $selfClose, $sourceStart, $sourceLength );
		$parent = $this->stack === [] ? null : end( $this->stack );
		$i = count( $this->nodes );
		if ( $i >= 100000 ) {
			throw new RuntimeException( 'Native info HTML exceeds node budget' );
		}
		$void = in_array( $name, self::VOID, true ) || $selfClose;
		$end = $sourceStart + $sourceLength;
		$this->nodes[] = [
			'name' => $name, 'attrs' => $attrs->getValues(), 'parent' => $parent,
			'children' => [], 'start' => $sourceStart, 'openEnd' => $end,
			'end' => $void ? $end : null,
			'blocked' => ( $parent !== null && $this->nodes[$parent]['blocked'] ) ||
				in_array( $name, self::BLOCKED, true ),
		];
		if ( $parent !== null ) {
			$this->nodes[$parent]['children'][] = $i;
		}
		if ( !$void ) {
			$this->stack[] = $i;
		}
	}

	public function endTag( $name, $sourceStart, $sourceLength ) {
		$this->nextHandler->endTag( $name, $sourceStart, $sourceLength );
		for ( $j = count( $this->stack ) - 1; $j >= 0; $j-- ) {
			$i = $this->stack[$j];
			if ( $this->nodes[$i]['name'] === $name ) {
				$this->nodes[$i]['end'] = $sourceStart + $sourceLength;
				$this->stack = array_slice( $this->stack, 0, $j );
				break;
			}
		}
	}
}
