<?php
if ( ! defined( 'ABSPATH' ) ) {
	exit;
}
get_header();
echo '<main class="icerik">';
while ( have_posts() ) {
	the_post();
	$halalmark_cats = get_the_category();
	$halalmark_cat  = $halalmark_cats ? $halalmark_cats[0] : null;
	echo '<article class="bolum makale"><p class="yol"><a href="' . esc_url( halalmark_list_url() ) . '">Makaleler</a>';
	if ( $halalmark_cat ) {
		echo ' / <a href="' . esc_url( get_category_link( $halalmark_cat ) ) . '">' . esc_html( $halalmark_cat->name ) . '</a>';
	}
	echo '</p>';
	the_title( '<h1>', '</h1>' );
	echo '<p class="ozet">' . esc_html( get_post_field( 'post_excerpt', get_the_ID() ) ) . '</p>';
	echo '<p class="tarih">Güncelleme: <time datetime="' . esc_attr( get_the_modified_date( 'c' ) ) . '">' . esc_html( get_the_modified_date( 'j F Y' ) ) . '</time></p>';
	the_content();
	echo '</article>';
	if ( $halalmark_cat ) {
		$halalmark_more = get_posts( array( 'numberposts' => 4, 'category' => $halalmark_cat->term_id, 'exclude' => array( get_the_ID() ), 'orderby' => 'date', 'order' => 'ASC' ) );
		if ( $halalmark_more ) {
			echo '<section class="bolum liste ilgili"><h2>Aynı konuda</h2>';
			halalmark_list( $halalmark_more );
			echo '</section>';
		}
	}
}
echo '</main>';
get_footer();
