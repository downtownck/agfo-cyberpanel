<?php
// Usage: wp eval-file koy.php sayfalar.json
kses_remove_filters();
$parent = 0;
foreach ( json_decode( file_get_contents( $args[0] ), true ) as $i => $p ) {
	$up = empty( $p['top'] ) ? $parent : 0;
	$path = $up ? 'helal-belge-tanima/' . $p['slug'] : $p['slug'];
	$old  = get_page_by_path( $path, OBJECT, 'page' );
	$id = wp_insert_post( wp_slash( array( 'ID' => $old ? $old->ID : 0, 'post_type' => 'page', 'post_status' => 'publish', 'post_author' => 1, 'post_parent' => $up, 'menu_order' => $i, 'post_name' => $p['slug'], 'post_title' => $p['title'], 'post_excerpt' => $p['excerpt'], 'post_content' => $p['content'], 'comment_status' => 'closed' ) ), true );
	if ( is_wp_error( $id ) ) { echo $id->get_error_message() . "\n"; exit( 1 ); }
	if ( ! $parent ) { $parent = $id; }
	echo "$id " . get_permalink( $id ) . "\n";
}
$ids = array( 'Ülkeler' => $parent, 'Pazar' => get_page_by_path( 'helal-pazari' )->ID );
$menu = wp_get_nav_menu_object( 'Ana menü' );
if ( $menu ) {
	$have = array_map( fn( $m ) => (int) $m->object_id, wp_get_nav_menu_items( $menu->term_id ) );
	foreach ( $ids as $t => $id ) {
		if ( ! in_array( $id, $have, true ) ) { wp_update_nav_menu_item( $menu->term_id, 0, array( 'menu-item-title' => $t, 'menu-item-object' => 'page', 'menu-item-object-id' => $id, 'menu-item-type' => 'post_type', 'menu-item-status' => 'publish' ) ); echo "menu: $t\n"; }
	}
}
wp_cache_flush();
