<?php
// Usage: wp eval-file uret.php istem.json [slug]
require_once ABSPATH . 'wp-admin/includes/image.php';
kses_remove_filters();
$bad = 0;
$only = $args[1] ?? '';
$tail = "\n\nPhotorealistic photograph taken with a real camera: natural textures, true-to-life colours, believable imperfections, correct anatomy and physics. Not an illustration, not a 3D render, no plastic look. No text, letters, numbers, logos, watermarks or brand names anywhere. No recognisable faces. No alcohol, no pork, no blood.";
foreach ( json_decode( file_get_contents( $args[0] ), true ) as $p ) {
	if ( $only && $only !== $p['slug'] ) { continue; }
	$post = get_page_by_path( $p['slug'], OBJECT, array( 'post', 'page' ) );
	if ( ! $post ) { WP_CLI::warning( 'yok ' . $p['slug'] ); continue; }
	$have = get_posts( array( 'post_type' => 'attachment', 'post_status' => 'inherit', 'numberposts' => 1, 'fields' => 'ids', 'meta_key' => '_hm_ai', 'meta_value' => $p['slug'] ) );
	if ( $have ) { echo $p['slug'] . " zaten var\n"; continue; }
	$text = $p['prompt'] . '.' . $tail;
	$f = function () use ( $text ) { return $text; };
	add_filter( 'agfo_ai_image_final_prompt', $f, 99 );
	$t = microtime( true );
	$r = AGFO_AIM_Image_Generator::generate( array( 'post_id' => 0, 'subject_scope' => 'prompt', 'extra' => $p['prompt'], 'aspect' => $p['aspect'], 'provider' => 'openai', 'model' => 'gpt-image-2.6-flare', 'quality' => 'medium' ) );
	remove_filter( 'agfo_ai_image_final_prompt', $f, 99 );
	if ( is_wp_error( $r ) ) { echo $p['slug'] . ' HATA ' . agfo_redact_secrets( $r->get_error_message() ) . "\n"; if ( ++$bad > 2 ) { exit( 1 ); } continue; }
	$raw  = (int) ( $r['attachment_id'] ?? $r['id'] ?? 0 );
	$path = $raw ? get_attached_file( $raw ) : '';
	if ( ! $path || ! is_file( $path ) ) { echo $p['slug'] . ' dosya yok ' . implode( ',', array_keys( $r ) ) . "\n"; exit( 1 ); }
	$im = new Imagick( $path ); $dim = $im->getImageWidth() . 'x' . $im->getImageHeight(); $im->stripImage(); $im->setImageFormat( 'webp' ); $im->setImageCompressionQuality( 82 );
	$up  = wp_upload_bits( $p['slug'] . '-foto.webp', null, $im->getImageBlob() );
	$aid = wp_insert_attachment( array( 'post_mime_type' => 'image/webp', 'post_title' => $p['alt'], 'post_excerpt' => 'Yapay zekâ ile üretildi', 'post_status' => 'inherit', 'post_author' => 1 ), $up['file'], $post->ID );
	wp_update_attachment_metadata( $aid, wp_generate_attachment_metadata( $aid, $up['file'] ) );
	update_post_meta( $aid, '_wp_attachment_image_alt', $p['alt'] );
	update_post_meta( $aid, '_hm_ai', $p['slug'] );
	wp_delete_attachment( $raw, true ); // the PNG made a moment ago by this script
	printf( "%s ek:%d %s %dKB %.0fsn %s\n", $p['slug'], $aid, $dim, filesize( $up['file'] ) / 1024, microtime( true ) - $t, wp_json_encode( $r['usage'] ?? null ) );
}
echo "BITTI\n";
