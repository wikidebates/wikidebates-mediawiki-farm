<?php

declare(strict_types=1);

use MediaWiki\MediaWikiServices;
use MediaWiki\Revision\RevisionRecord;
use MediaWiki\Title\Title;
use Wikimedia\Rdbms\IDBAccessObject;

/** Runs only through LabCategoryForms after its private database guard. */
final class SelectedCategoryLabelBenchmark {
	private static function check( bool $ok, string $reason ): void {
		if ( !$ok ) {
			throw new RuntimeException( $reason );
		}
	}

	/** Instrument exact helper methods, not an independent model of the algorithm. */
	private static function probe( string $class, string $name ): string {
		$method = new ReflectionMethod( $class, 'selectedLabels' );
		$source = implode( '', array_slice( file( $method->getFileName() ),
			$method->getStartLine() - 1, $method->getEndLine() - $method->getStartLine() + 1 ) );
		$anchor = '$revision = $services->getRevisionLookup()->getRevisionByTitle(';
		self::check( substr_count( $source, $anchor ) === 1, 'Revision lookup anchor changed.' );
		$source = str_replace( $anchor, '++self::$revisionCalls; ' . $anchor, $source );
		// The counter is a call count, not a SQL query count.
		eval( 'final class ' . $name . ' { public static int $revisionCalls = 0;' . $source . '}' );
		return $name;
	}

	private static function visible( string $class, array $values, array $args ): array {
		$labels = $class::selectedLabels( $values, $args );
		return array_map( static fn ( string $value ): string => $labels[$value] ?? $value, $values );
	}

	private static function median( array $samples ): float {
		sort( $samples, SORT_NUMERIC );
		return round( $samples[intdiv( count( $samples ), 2 )], 3 );
	}

	public static function run( MediaWikiServices $services, callable $save, callable $emit ): void {
		$old = self::probe( SelectedCategoryLabelsReference::class, 'WDLabelsReferenceProbe' );
		$new = self::probe( DeferredCategoryPatch::class, 'WDLabelsCandidateProbe' );
		$args = [ 'wd category display title' => true, 'max values' => 1 ];
		$a = 'WD lab Alpha (A)';
		$b = "WD lab Beta's (B)";
		$plain = 'WD catalogue 001';
		$hidden = 'WD lab Hidden label';
		$redundant = 'WD lab Redundant label';
		$formatted = 'WD lab Formatted label';
		$escaped = 'WD lab Escaped label';
		foreach ( [
			$hidden => 'WD lab private synthetic label',
			$redundant => $redundant,
			$formatted => '<i>WD lab formatted label</i>',
			$escaped => 'WD lab &amp; label',
		] as $name => $display ) {
			$id = $save( Title::newFromText( $name ), 'Synthetic label case. {{DISPLAYTITLE:' . $display . '}}' );
			if ( $name === $hidden ) {
				$hiddenRevision = $id;
			}
		}
		$title = Title::newFromText( $hidden );
		$properties = $services->getPageProps()->getProperties( $title, 'displaytitle' );
		self::check( isset( $properties[$title->getArticleID()] ), 'Hidden fixture has no displaytitle.' );
		// Synthetic rev_deleted fixture, intentionally retain the stale page_props
		// row to exercise the confidentiality check. Never a production revision.
		$db = $services->getConnectionProvider()->getPrimaryDatabase();
		$db->newUpdateQueryBuilder()->update( 'revision' )
			->set( [ 'rev_deleted' => RevisionRecord::DELETED_TEXT ] )
			->where( [ 'rev_id' => $hiddenRevision, 'rev_page' => $title->getArticleID() ] )
			->caller( __METHOD__ )->execute();
		$services->getDBLoadBalancerFactory()->commitPrimaryChanges( __METHOD__ );
		$revision = $services->getRevisionLookup()->getRevisionByTitle( $title, 0, IDBAccessObject::READ_LATEST );
		self::check( $revision && $revision->getVisibility() !== 0, 'Hidden fixture was not suppressed.' );

		$cases = [
			'ordinary' => [ [ $plain ], $args, 1, 0 ],
			'homonym-a' => [ [ $a ], $args, 1, 1 ],
			'homonym-b' => [ [ $b ], $args, 1, 1 ],
			'red-link' => [ [ 'WD lab Missing (red link)' ], $args, 1, 0 ],
			'redundant' => [ [ $redundant ], $args, 1, 0 ],
			'formatted' => [ [ $formatted ], $args, 1, 1 ],
			'escaped' => [ [ $escaped ], $args, 1, 1 ],
			'hidden-latest-stale-property' => [ [ $hidden ], $args, 1, 1 ],
			'underscore-alias' => [ [ str_replace( ' ', '_', $plain ) ], $args, 1, 1 ],
			'lowercase-alias' => [ [ lcfirst( $plain ) ], $args, 1, 1 ],
			'multiple' => [ [ $a, $b, $plain ], $args, 3, 3 ],
			'fragment' => [ [ $plain . '#section' ], $args, 0, 0 ],
			'invalid-title' => [ [ 'Bad [title]' ], $args, 0, 0 ],
			'empty' => [ [], $args, 0, 0 ],
			'display-disabled' => [ [ $a ], [ 'wd category display title' => false ], 0, 0 ],
		];
		foreach ( $cases as $case => [ $values, $options, $oldCalls, $newCalls ] ) {
			$old::$revisionCalls = $new::$revisionCalls = 0;
			$before = self::visible( $old, $values, $options );
			$after = self::visible( $new, $values, $options );
			self::check( $before === $after, 'Visible label differs: ' . $case );
			self::check( $old::$revisionCalls === $oldCalls && $new::$revisionCalls === $newCalls,
				'Unexpected revision lookup count: ' . $case . ' ' . $old::$revisionCalls . '/' . $new::$revisionCalls );
			if ( $case === 'hidden-latest-stale-property' ) {
				self::check( $after === [ $hidden ], 'Hidden label exposed.' );
			}
			$emit( [ 'type' => 'label-case', 'case' => $case, 'equal' => true,
				'reference_revision_calls' => $oldCalls, 'candidate_revision_calls' => $newCalls ] );
		}
		$plainTitles = array_map( static fn ( int $i ): string => sprintf( 'WD catalogue %03d', $i ), range( 1, 40 ) );
		$sets = [
			'40-distinct-plain' => $plainTitles,
			'40-repeated-plain' => array_fill( 0, 40, $plain ),
			'40-mixed' => array_merge( array_slice( $plainTitles, 0, 38 ), [ $a, $b ] ),
			'40-distinct-labels-repeated' => array_merge( array_fill( 0, 20, $a ), array_fill( 0, 20, $b ) ),
		];
		foreach ( $sets as $case => $titles ) {
			$samples = [ 'reference' => [], 'candidate' => [] ];
			$counts = [ 'reference' => [], 'candidate' => [] ];
			// Alternate the order to reduce warm-cache and scheduling bias.
			// Report warm repeated CLI timings; these are not cold HTTP timings.
			for ( $round = 0; $round < 9; ++$round ) {
				$classes = $round % 2 === 0
					? [ 'reference' => $old, 'candidate' => $new ]
					: [ 'candidate' => $new, 'reference' => $old ];
				$results = [];
				foreach ( $classes as $variant => $class ) {
					$class::$revisionCalls = 0;
					$start = hrtime( true );
					$results[$variant] = array_map( static fn ( string $value ): string =>
						self::visible( $class, [ $value ], $args )[0], $titles );
					$elapsed = ( hrtime( true ) - $start ) / 1000000;
					if ( $round > 0 ) {
						$samples[$variant][] = round( $elapsed, 3 );
						$counts[$variant][] = $class::$revisionCalls;
					}
				}
				self::check( $results['reference'] === $results['candidate'], 'Benchmark label mismatch: ' . $case );
			}
			$emit( [ 'type' => 'label-benchmark', 'case' => $case, 'values_per_round' => count( $titles ),
				'rounds' => 8, 'warm_cache' => true, 'reference_ms' => self::median( $samples['reference'] ),
				'candidate_ms' => self::median( $samples['candidate'] ), 'samples_ms' => $samples,
				'revision_lookup_calls' => $counts, 'equal' => true ] );
		}
		$emit( [ 'type' => 'label-summary', 'cases' => count( $cases ), 'benchmarks' => count( $sets ), 'completed' => true ] );
	}
}
