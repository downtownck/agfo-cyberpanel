<?php
// Halal Mark: CMX Flex settings, guide page, featured images. Safe to run again.
require_once ABSPATH . 'wp-admin/includes/image.php';
kses_remove_filters();
$dir = rtrim( $args[0], '/' );
$pics = json_decode( file_get_contents( "$dir/gorsel.json" ), true );
$ids = array();
foreach ( $pics as $p ) {
	$post = get_page_by_path( $p['slug'], OBJECT, 'post' );
	if ( ! $post ) { WP_CLI::warning( $p['slug'] ); continue; }
	$old = get_posts( array( 'post_type' => 'attachment', 'post_status' => 'inherit', 'numberposts' => 1, 'fields' => 'ids', 'meta_key' => '_hm_src', 'meta_value' => $p['src'] ) );
	if ( $old ) { $aid = $old[0]; } else {
		$im = new Imagick( "$dir/{$p['file']}" );
		$im->setImageBackgroundColor( 'white' );
		$im = $im->mergeImageLayers( Imagick::LAYERMETHOD_FLATTEN );
		$im->transformImageColorspace( Imagick::COLORSPACE_SRGB );
		$max = 'helal-haram-supheli' === $p['slug'] ? 1920 : 1280;
		if ( $im->getImageWidth() > $max ) { $im->resizeImage( $max, 0, Imagick::FILTER_LANCZOS, 1 ); }
		$im->stripImage(); $im->setImageFormat( 'webp' ); $im->setImageCompressionQuality( 78 );
		$up = wp_upload_bits( $p['slug'] . '.webp', null, $im->getImageBlob() );
		if ( $up['error'] ) { WP_CLI::warning( $up['error'] ); continue; }
		$aid = wp_insert_attachment( array( 'post_mime_type' => 'image/webp', 'post_title' => $p['alt'], 'post_excerpt' => $p['author'] . ' / Wikimedia Commons (' . $p['lic'] . ')', 'post_content' => $p['src'], 'post_status' => 'inherit', 'post_author' => 1 ), $up['file'], $post->ID );
		wp_update_attachment_metadata( $aid, wp_generate_attachment_metadata( $aid, $up['file'] ) );
		update_post_meta( $aid, '_wp_attachment_image_alt', $p['alt'] );
		update_post_meta( $aid, '_hm_src', $p['src'] );
	}
	set_post_thumbnail( $post->ID, $aid );
	$ids[ $p['slug'] ] = $aid;
	// References box and image credit: block-level styling only.
	$c = $post->post_content;
	if ( false === strpos( $c, 'hm-gorsel' ) ) {
		$c = preg_replace( '~<!-- wp:html -->\s*<section class="kaynakca"><h2>Kaynakça</h2>(<ul>.*?</ul>)</section>\s*<!-- /wp:html -->~su',
			'<!-- wp:group {"className":"hm-kaynakca","style":{"color":{"background":"#eef4f1"},"border":{"radius":"14px"},"spacing":{"padding":{"top":"24px","right":"28px","bottom":"24px","left":"28px"},"margin":{"top":"44px"}},"typography":{"fontSize":"15px"}},"layout":{"type":"default"}} -->' . "\n" .
			'<div class="wp-block-group hm-kaynakca has-background" style="border-radius:14px;background-color:#eef4f1;margin-top:44px;padding-top:24px;padding-right:28px;padding-bottom:24px;padding-left:28px;font-size:15px"><!-- wp:heading -->' . "\n" . '<h2 class="wp-block-heading">Kaynakça</h2>' . "\n<!-- /wp:heading -->\n\n<!-- wp:html -->\n$1\n<!-- /wp:html --></div>\n<!-- /wp:group -->", $c, 1, $n );
		if ( 1 !== $n ) { WP_CLI::warning( 'kaynakca ' . $p['slug'] ); }
		$c .= "\n\n" . '<!-- wp:paragraph {"className":"hm-gorsel","style":{"typography":{"fontSize":"14px"}}} -->' . "\n" . '<p class="hm-gorsel" style="font-size:14px">Görsel: ' . esc_html( $p['author'] ) . ', ' . $p['lic'] . ', <a href="' . esc_url( $p['src'] ) . '">Wikimedia Commons</a></p>' . "\n<!-- /wp:paragraph -->";
		wp_update_post( wp_slash( array( 'ID' => $post->ID, 'post_content' => $c ) ) );
	}
}
// Old front page stays as a draft for going back; its content becomes the guide page.
$front = (int) get_option( 'page_on_front' );
if ( ! get_page_by_path( 'ana-sayfa-eski-tema' ) && ! get_posts( array( 'post_type' => 'page', 'post_status' => 'draft', 'name' => 'ana-sayfa-eski-tema' ) ) ) {
	wp_insert_post( wp_slash( array( 'post_type' => 'page', 'post_status' => 'draft', 'post_title' => 'Ana sayfa (eski tema)', 'post_name' => 'ana-sayfa-eski-tema', 'post_content' => get_post( $front )->post_content, 'post_author' => 1 ) ) );
}
$guide = get_page_by_path( 'helal-rehberi' );
$g = array( 'post_type' => 'page', 'post_status' => 'publish', 'post_title' => 'Helal rehberi', 'post_name' => 'helal-rehberi', 'post_excerpt' => 'Helalin ne anlama geldiği, nerede bozulabileceği ve nasıl gösterildiği: hammaddeden rafa kısa bir rehber.', 'post_content' => file_get_contents( "$dir/rehber.html" ), 'post_author' => 1, 'comment_status' => 'closed' );
if ( $guide ) { $g['ID'] = $guide->ID; }
$gid = wp_insert_post( wp_slash( $g ) );
set_post_thumbnail( $gid, $ids['oic-smiic-standartlari'] );
wp_update_post( array( 'ID' => $front, 'post_content' => '', 'post_title' => 'Ana sayfa' ) );
set_post_thumbnail( (int) get_option( 'page_for_posts' ), $ids['helal-ve-tayyib'] );
// Menus.
$mk = function ( $name ) { $m = wp_get_nav_menu_object( $name ); if ( $m ) { wp_delete_nav_menu( $m->term_id ); } return wp_create_nav_menu( $name ); };
$cats = get_categories( array( 'orderby' => 'term_id', 'hide_empty' => true ) );
$main = $mk( 'Ana menü' );
$add = function ( $menu, $type, $obj, $id, $title, $parent = 0 ) { return wp_update_nav_menu_item( $menu, 0, array( 'menu-item-type' => $type, 'menu-item-object' => $obj, 'menu-item-object-id' => $id, 'menu-item-title' => $title, 'menu-item-parent-id' => $parent, 'menu-item-status' => 'publish' ) ); };
$top = $add( $main, 'post_type', 'page', (int) get_option( 'page_for_posts' ), 'Makaleler' );
foreach ( $cats as $c ) { $add( $main, 'taxonomy', 'category', $c->term_id, $c->name, $top ); }
$add( $main, 'post_type', 'page', $gid, 'Helal rehberi' );
$add( $main, 'post_type', 'post', get_page_by_path( 'helal-belgesi-dogrulama', OBJECT, 'post' )->ID, 'Belge doğrulama' );
$foot = $mk( 'Alt menü' );
foreach ( $cats as $c ) { $add( $foot, 'taxonomy', 'category', $c->term_id, $c->name ); }
// Theme settings.
$pid = function ( $s ) { return get_page_by_path( $s, OBJECT, 'post' )->ID; };
update_option( 'sticky_posts', array( $pid( 'helal-kesim-sartlari' ), $pid( 'gidada-alkol' ), $pid( 'helal-belgesi-dogrulama' ), $pid( 'e-kodlari' ) ) );
$mods = array(
	'preset' => 'shopify', 'primary_color' => '#0a4a3d', 'accent_color' => '#9a6c06', 'hero_bg_color' => '#07382e', 'footer_bg' => '#07382e',
	'front_page_layout' => 'editorial', 'front_hero_enabled' => true, 'front_hero_title' => 'Helal, etikette değil tedarikte başlar.',
	'front_hero_text' => 'Bir ürünün helal kalması hammaddeden rafa kadar her adıma bağlıdır. Burada kaynakçalı makaleler ve sade bir rehber bulabilirsiniz.',
	'front_hero_image' => $ids['helal-haram-supheli'],
	'front_hero_button_1_text' => 'Makaleleri okuyun', 'front_hero_button_1_link_type' => 'custom', 'front_hero_button_1_url' => home_url( '/makaleler/' ),
	'front_hero_button_2_text' => 'Rehbere bakın', 'front_hero_button_2_link_type' => 'custom', 'front_hero_button_2_url' => home_url( '/helal-rehberi/' ),
	'front_editorial_show_gateways' => false, 'front_editorial_show_quote' => false, 'front_editorial_show_rss' => false,
	'front_editorial_featured_post' => $pid( 'jelatin' ), 'front_editorial_latest_count' => 5,
	'front_editorial_feature_kicker' => '', 'front_editorial_feature_title' => 'Öne çıkan ve son yazılar',
	'front_editorial_categories_kicker' => '', 'front_editorial_categories_title' => 'Konular',
	'front_editorial_picks_kicker' => '', 'front_editorial_picks_title' => 'Çok sorulanlar',
	'footer_col_1_type' => 'text', 'footer_col_1_title' => 'Halal Mark', 'footer_col_1_text' => 'Helal gıda, kesim, katkı maddeleri ve standartlar üzerine kaynakçalı bilgi sitesi.',
	'footer_col_2_type' => 'menu', 'footer_col_2_title' => 'Konular', 'footer_col_2_menu' => $foot,
	'footer_col_3_type' => 'text', 'footer_col_3_title' => 'Bilgi', 'footer_col_3_text' => 'Bu site bilgilendirme amaçlıdır, helal belgesi vermez.',
	'footer_copyright' => '© {year} {site_name}', 'footer_align' => 'left', 'related_count' => 3,
);
$all = (array) get_option( 'theme_mods_cmx-flex', array() );
foreach ( $mods as $k => $v ) { $all[ 'cmxflex_' . $k ] = $v; }
$all['nav_menu_locations'] = array( 'primary' => $main );
update_option( 'theme_mods_cmx-flex', $all );
update_option( 'cmxflex_palette_v5', 'shopify', false );
WP_CLI::success( count( $ids ) . ' gorsel, rehber ' . $gid );
