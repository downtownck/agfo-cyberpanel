<?php
if ( ! defined( 'ABSPATH' ) ) {
	exit;
}
get_header();
echo '<main class="icerik">';
if ( is_front_page() ) {
	while ( have_posts() ) {
		the_post();
		the_content();
	}
	halalmark_front_articles();
} elseif ( is_home() ) {
	echo '<section class="bolum liste"><h1>Makaleler</h1>';
	foreach ( get_categories( array( 'orderby' => 'term_id' ) ) as $halalmark_cat ) {
		halalmark_cat_block( $halalmark_cat );
	}
	echo '</section>';
} elseif ( is_category() ) {
	echo '<section class="bolum liste"><p class="yol"><a href="' . esc_url( halalmark_list_url() ) . '">Makaleler</a></p><h1>' . esc_html( single_cat_title( '', false ) ) . '</h1>';
	halalmark_list( get_posts( array( 'numberposts' => 100, 'category' => get_queried_object_id(), 'orderby' => 'date', 'order' => 'ASC' ) ) );
	echo '</section>';
} elseif ( is_singular() || is_404() ) {
	if ( is_404() ) {
		echo '<section class="bolum"><h1>Sayfa bulunamadı</h1><p><a href="' . esc_url( halalmark_list_url() ) . '">Makalelere git</a></p></section>';
	}
	while ( have_posts() ) {
		the_post();
		echo '<section class="bolum">';
		the_title( '<h1>', '</h1>' );
		the_content();
		echo '</section>';
	}
} else {
	echo '<section class="bolum liste"><h1>Makaleler</h1>';
	halalmark_list( $GLOBALS['wp_query']->posts );
	echo '</section>';
}
echo '</main>';
get_footer();
