<?php
// Import articles; safe to run again (matches by slug).
$file = $args[0];
$items = json_decode( file_get_contents( $file ), true );
if ( ! $items ) { WP_CLI::error( 'json' ); }
kses_remove_filters();
$page = get_page_by_path( 'makaleler' );
$pid = $page ? $page->ID : wp_insert_post( array( 'post_type' => 'page', 'post_status' => 'publish', 'post_title' => 'Makaleler', 'post_name' => 'makaleler', 'post_author' => 1 ) );
wp_update_post( array( 'ID' => $pid, 'post_status' => 'publish' ) );
update_option( 'page_for_posts', $pid );
$cats = array();
foreach ( array( 'Temel kavramlar' => 'temel-kavramlar', 'Et ve kesim' => 'et-ve-kesim', 'Katkı ve bileşenler' => 'katki-ve-bilesenler', 'Üretim ve tedarik' => 'uretim-ve-tedarik', 'Standartlar ve belgelendirme' => 'standartlar-ve-belgelendirme', 'Gıda dışı alanlar' => 'gida-disi-alanlar' ) as $n => $s ) {
	$t = get_term_by( 'slug', $s, 'category' );
	$cats[ $s ] = $t ? $t->term_id : wp_insert_term( $n, 'category', array( 'slug' => $s ) )['term_id'];
}
$t0 = strtotime( '2026-12-27 09:00:00' );
foreach ( $items as $i => $a ) {
	$old = get_page_by_path( $a['slug'], OBJECT, 'post' );
	$d = gmdate( 'Y-m-d H:i:s', $t0 + $i * 60 );
	$p = array( 'post_type' => 'post', 'post_status' => 'publish', 'post_title' => $a['title'], 'post_name' => $a['slug'], 'post_excerpt' => $a['excerpt'], 'post_content' => $a['content'], 'post_author' => 1, 'post_category' => array( $cats[ $a['catslug'] ] ), 'post_date' => $d, 'comment_status' => 'closed', 'ping_status' => 'closed' );
	if ( $old ) { $p['ID'] = $old->ID; }
	$r = wp_insert_post( wp_slash( $p ), true );
	if ( is_wp_error( $r ) ) { WP_CLI::warning( $a['slug'] . ' ' . $r->get_error_message() ); }
}
WP_CLI::success( count( $items ) . ' / yayinda ' . wp_count_posts()->publish );
