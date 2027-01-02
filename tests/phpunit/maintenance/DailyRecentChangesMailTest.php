<?php

namespace MediaWiki\Tests\Maintenance;

use DailyRecentChangesMail;
use DateTimeImmutable;
use DateTimeZone;
use MediaWiki\MainConfigNames;
use Wikimedia\Timestamp\ConvertibleTimestamp;

require_once dirname( __DIR__, 3 ) . '/maintenance/dailyRecentChangesMail.php';

/**
 * @covers \DailyRecentChangesMail
 * @group Database
 */
class DailyRecentChangesMailTest extends MaintenanceBaseTestCase {

	protected function getMaintenanceClass() {
		return DailyRecentChangesMail::class;
	}

	/**
	 * @dataProvider provideDays
	 */
	public function testDailyReport( bool $excludedEdit, bool $otherEdit ) {
		$this->setMwGlobals( 'wgWikidebatesDailyRecentChangesExcludedUsers', [ 'ExcludedEditor' ] );
		$this->overrideConfigValue( MainConfigNames::EnableEmail, true );

		$excluded = $this->getServiceContainer()->getUserFactory()->newFromName( 'ExcludedEditor' );
		if ( !$excluded->isRegistered() ) {
			$this->assertStatusGood( $excluded->addToDatabase() );
		}
		$other = $this->getTestUser()->getUser();
		$page = $this->getExistingTestPage();
		$this->truncateTable( 'recentchanges' );

		$yesterday = new DateTimeImmutable( 'yesterday 12:00:00', new DateTimeZone( 'Europe/Paris' ) );
		ConvertibleTimestamp::setFakeTime( $yesterday->setTimezone( new DateTimeZone( 'UTC' ) )->format( 'YmdHis' ) );

		if ( $excludedEdit ) {
			$this->assertStatusGood( $this->editPage(
				$page, 'Excluded content', 'Excluded summary', NS_MAIN, $excluded
			) );
		}
		if ( $otherEdit ) {
			$this->assertStatusGood( $this->editPage(
				$page, 'Other content', 'Other summary: c&#39;est &eacute; &#x0153; &amp; &lt;b&gt; café &amp;#39; &unknown;', NS_MAIN, $other
			) );
		}

		$mails = [];
		$this->setTemporaryHook( 'AlternateUserMailer', static function (
			$headers, $to, $from, $subject, $body
		) use ( &$mails ) {
			$mails[] = [ $subject, $body ];
			return false;
		} );

		$this->maintenance->execute();

		$date = $yesterday->format( 'd/m/Y' );
		$this->assertCount( 2, $mails );
		foreach ( $mails as [ $subject, $body ] ) {
			$this->assertStringNotContainsString( 'ExcludedEditor', $body );
			$this->assertStringNotContainsString( 'Excluded summary', $body );
			if ( $otherEdit ) {
				$this->assertSame( "Résumé quotidien — 1 modification le $date", $subject );
				$this->assertStringContainsString( 'Modifications de contenus (1)', $body );
				$this->assertStringContainsString( "Résumé : Other summary: c'est é œ & <b> café &#39; &unknown;\n", $body );
			} else {
				$this->assertSame( "Résumé quotidien — aucune modification le $date", $subject );
				$this->assertSame( "Aucune modification le $date.\n", $body );
			}
		}
	}

	public static function provideDays(): array {
		return [
			'no edits' => [ false, false ],
			'excluded editor only' => [ true, false ],
			'mixed editors' => [ true, true ],
			'other editor only' => [ false, true ],
		];
	}
}
