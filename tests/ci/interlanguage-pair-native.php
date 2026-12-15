<?php
/** Disposable native two-wiki lease fixture, never a production endpoint. */
use MediaWiki\Context\RequestContext;
use MediaWiki\Extension\Wikidebates\Reading\FileSecurityFence as Fence;
use MediaWiki\Extension\Wikidebates\Reading\InterlanguageReplayFence as Pair;
use MediaWiki\MediaWikiServices;
use MediaWiki\Title\Title;
use MediaWiki\WikiMap\WikiMap;

if ( PHP_SAPI !== 'cli' || getenv( 'CI' ) !== 'true' ||
	getenv( 'GITHUB_ACTIONS' ) !== 'true' ||
	getenv( 'WD_INTERLANGUAGE_CACHE_BOUNDARY' ) !== '1' ||
	!in_array( WikiMap::getCurrentWikiId(), [ 'ill_ci_fr', 'ill_ci_en' ], true ) ) {
	throw new RuntimeException( 'Wrong disposable pair native context' );
}
$services = MediaWikiServices::getInstance();
$config = $services->getMainConfig();
$review = $config->get( Pair::CONFIG );
$root = getenv( 'WD_BOUNDARY_CONFIG' );
if ( !is_array( $review ) || !is_string( $root ) ||
	$review['directory'] !== $root . '/boundary-pair-fence' ||
	array_keys( $review['epochs'] ) !== [ 'ill_ci_fr', 'ill_ci_en' ] ) {
	throw new RuntimeException( 'Wrong disposable pair descriptor' );
}
$directory = $review['directory'];
$wiki = WikiMap::getCurrentWikiId();
$action = getenv( 'WD_CI_PAIR_NATIVE_ACTION' );
$result = null;
switch ( $action ) {
	case 'init':
		if ( $wiki !== 'ill_ci_fr' ) {
			throw new RuntimeException( 'Wrong initializer' );
		}
		foreach ( $review['epochs'] as $name => $epoch ) {
			if ( !Fence::rotate( $directory, Pair::marker( $name ), null, $epoch ) ) {
				throw new RuntimeException( 'Disposable initialization refused' );
			}
		}
		// Model the independent local V3 marker on BOTH disposable wikis.
		foreach ( $review['epochs'] as $name => $epoch ) {
			if ( !Fence::rotate( $directory, $name, null, str_repeat( 'd', 64 ) ) ) {
				throw new RuntimeException( 'Disposable local marker initialization refused' );
			}
		}
		$result = true;
		break;
	case 'withdraw':
		// Exercise the exact strict CLI-only primitive in the real wiki
		// runtime. This minimal lab does not register the full Core
		// extension, so it does not exercise the maintenance wrapper.
		$result = Pair::withdrawForConfigurationChange( $config,
			(string)getenv( 'WD_CI_PAIR_EXPECTED_WIKI' ),
			(string)getenv( 'WD_CI_PAIR_EXPECTED_EPOCH' ) );
		break;
	case 'rotate':
		$result = Fence::rotate( $directory, Pair::marker( $wiki ), 'revoked',
			getenv( 'WD_CI_PAIR_NEXT_EPOCH' ) );
		break;
	case 'observe':
	case 'hold':
		$handles = Pair::acquireForPair( $config, 'ill_ci_fr', 'ill_ci_en' );
		$result = $handles !== null;
		if ( $handles !== null ) {
			try {
				if ( $action === 'hold' ) {
					if ( $wiki !== 'ill_ci_en' ||
						file_put_contents( $directory . '/holder-ready', "held\n" ) !== 5 ) {
						throw new RuntimeException( 'Could not announce disposable pair holder' );
					}
					$deadline = hrtime( true ) + 90_000_000_000;
					do {
						clearstatcache( true, $directory . '/holder-release' );
						if ( is_file( $directory . '/holder-release' ) ) {
							break;
						}
						if ( hrtime( true ) >= $deadline ) {
							throw new RuntimeException( 'Disposable pair lease timed out' );
						}
						usleep( 20000 );
					} while ( true );
				}
			} finally {
				Pair::release( $handles );
			}
		}
		break;
	case 'move':
	case 'delete':
	case 'merge':
		$user = $services->getUserFactory()->newFromName( 'Admin' );
		if ( !$user || !$user->isRegistered() ) {
			throw new RuntimeException( 'No disposable Admin' );
		}
		$context = RequestContext::getMain();
		$context->setUser( $user );
		$reason = 'Disposable pair native guard fixture';
		if ( $action === 'move' && $wiki === 'ill_ci_fr' ) {
			$source = Title::newFromText( 'WD cache boundary fence move' );
			$dest = Title::newFromText( 'WD cache boundary fence moved' );
			$context->setTitle( $source );
			$status = $services->getMovePageFactory()->newMovePage( $source, $dest )
				->move( $user, $reason, false );
		} elseif ( $action === 'delete' && $wiki === 'ill_ci_en' ) {
			$source = Title::newFromText( 'WD cache boundary fence delete' );
			$context->setTitle( $source );
			$page = $services->getWikiPageFactory()->newFromTitle( $source );
			$status = $services->getDeletePageFactory()->newDeletePage( $page, $user )
				->forceImmediate( true )->deleteUnsafe( $reason );
		} elseif ( $action === 'merge' && $wiki === 'ill_ci_fr' ) {
			$source = Title::newFromText( 'WD cache boundary fence merge source' );
			$dest = Title::newFromText( 'WD cache boundary fence merge destination' );
			$context->setTitle( $source );
			$status = $services->getMergeHistoryFactory()->newMergeHistory( $source, $dest )
				->merge( $user, $reason );
		} else {
			throw new RuntimeException( 'Wrong disposable mutation context' );
		}
		if ( getenv( 'WD_CI_PAIR_EXPECT_REFUSAL' ) === '1' ) {
			if ( $status->isOK() || !$status->hasMessage( 'wikidebates-file-security-fence-unavailable' ) ) {
				throw new RuntimeException( 'Expected native fence refusal: ' . $status );
			}
			$result = 'refused';
		} else {
			if ( !$status->isOK() ) {
				throw new RuntimeException( 'Expected native mutation success: ' . $status );
			}
			$result = 'committed';
		}
		break;
	default:
		throw new RuntimeException( 'Unknown disposable pair action' );
}
echo 'WD_PAIR_NATIVE ' . json_encode( $result, JSON_THROW_ON_ERROR ) . "\n";
