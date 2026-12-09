<?php

require_once dirname( __DIR__, 2 ) . '/maintenance/WikidebatesSmwContentInventory.php';

function check( bool $value, string $message ): void {
	if ( !$value ) {
		throw new RuntimeException( $message );
	}
}

function hasSignal( string $text, string $signal, string $kind = 'lexical' ): bool {
	return in_array( $signal, WikidebatesSmwContentInventory::signals( $text )[$kind], true );
}

foreach ( [
	[ '{{#ask:[[Catégorie:Débat]]|format=table}}', 'semantic_query' ],
	[ '{{#show:Page|?Argument number}}', 'semantic_query' ],
	[ '{{#a<!-- comment -->sk: [[Page]] }}', 'semantic_query' ],
	[ '[[Numéro d’argument::123| ]]', 'semantic_annotation' ],
	[ '{{#subobject:|Rubrique=Politique}}', 'semantic_write' ],
	[ '{{#set:Parent=Exemple}}', 'semantic_write' ],
	[ '[[Attribut:Rubrique]]', 'semantic_namespace_reference' ],
	[ '[[Special:Ask]]', 'semantic_special_reference' ],
	[ '{{{field|topic|values from property=Topic}}}', 'pageforms_property_parameter' ],
	[ '{{#display_map:48.8,2.3}}', 'maps_function' ],
	[ '<display_points>Paris</display_points>', 'maps_tag' ],
	[ 'mw["smw"].ask()', 'semantic_lua' ],
	[ '{{#{{{function}}}:Page}}', 'dynamic_parser_name' ],
] as [ $source, $signal ] ) {
	check( hasSignal( $source, $signal ), 'Missing: ' . $signal );
}
check( hasSignal( '<!-- {{#ask:x}} -->', 'semantic_query', 'example_or_comment' ), 'Comment lost' );
check( hasSignal( '<nowiki>[[Property::Value]]</nowiki>', 'semantic_annotation', 'example_or_comment' ), 'Example lost' );
check( !hasSignal( '<nowiki>{{#ask:x}}</nowiki>', 'semantic_query' ), 'Example promoted' );
foreach ( [
	'{{#argument:render|Titre=x}}', '{{#debate:render}}', '{{#argumentmap:render}}',
	'{{#recentdebates:active}}', '{{#recentdebatechanges:page=X}}', '{{#queryformlink:form=X}}',
	'{{{field|x|values from category=Topics}}}', '[[Category:Topics]]', 'Semantic search vectorielle',
] as $source ) {
	check( WikidebatesSmwContentInventory::signals( $source ) === [
		'lexical' => [], 'example_or_comment' => [],
	], 'Native source misclassified: ' . $source );
}
check( !WikidebatesSmwContentInventory::templateCandidate(
	WikidebatesSmwContentInventory::signals( '{{#{{{function}}}:x}}' )
), 'Dynamic-only template promoted' );
check( WikidebatesSmwContentInventory::archived( 3200, [ 3200, 3201 ] ), 'Archive missed' );
check( !WikidebatesSmwContentInventory::archived( 3200, [] ), 'Unprotected archive promoted' );
check( !in_array( 106, WikidebatesSmwContentInventory::LEGACY_NAMESPACES, true ), 'Form namespace must survive' );
check( !in_array( 107, WikidebatesSmwContentInventory::LEGACY_NAMESPACES, true ), 'Form talk namespace must survive' );
echo "SMW_CONTENT_LEXICAL_FIXTURES=PASS\n";
